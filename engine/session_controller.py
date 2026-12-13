"""Live session state; persistent scores derive from the database. Commands run on server IOLoop."""
from dataclasses import replace
import json
from time import monotonic
from datetime import datetime, timezone, timedelta
from engine.timer import Countdown
from engine.question_bank import duration_seconds
from engine.scoring import normalized_score
from engine.state import State, Phase
from engine.randomizer import mode_labels

DURATIONS = (3,4,5)

def utc_now():
    return datetime.now(timezone.utc)

class SessionController:
    def __init__(self, randomizer, schedule, clock=monotonic, *, settings_store=None, session_store=None, wall_clock=utc_now):
        self.randomizer = randomizer
        self.schedule = schedule
        self.clock = clock
        self.wall_clock = wall_clock
        self.settings_store = settings_store
        self.session_store = session_store
        self._startup_context = None
        self.session_id = None
        self.round_id = None
        self.unfinished_session = session_store.unfinished() if session_store is not None else None
        self.state = State(**(settings_store.load() if settings_store is not None else {}))
        self._listeners = set()
        self.repeat_questions = settings_store.repeat_questions() if settings_store is not None and hasattr(settings_store,'repeat_questions') else True

    def subscribe(self, listener):
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    def _publish(self, **changes):
        self.state = replace(self.state, revision=self.state.revision+1, **changes)
        for listener in tuple(self._listeners):
            try:
                listener(self.state)
            except Exception:
                import logging
                logging.exception('Session subscriber failed')

    def _require(self, *phases):
        if self.state.phase not in phases:
            raise RuntimeError(f'Command not allowed in {self.state.phase.value}')

    def abandon_previous(self, session_id, *, confirmed=False):
        self._require(Phase.NO_SESSION)
        if confirmed is not True:
            raise ValueError('Confirm abandonment first')
        if self.unfinished_session is None or self.unfinished_session[0]!=session_id:
            raise RuntimeError('No matching unfinished session')
        self.session_store.abandon(session_id)
        self.unfinished_session = None
        self._publish()

    def recovery_status(self):
        """Read-only status for the administrator recovery panel."""
        if self.state.phase!=Phase.NO_SESSION or self.unfinished_session is None:
            return None
        from database.recovery import read_snapshot
        snapshot=read_snapshot(self.session_store.database.engine.url.database)
        if snapshot is None or snapshot.session['session_id']!=self.unfinished_session[0]:
            raise RuntimeError('Unfinished session changed; restart application')
        return snapshot

    def resume_session(self, session_id):
        self._require(Phase.NO_SESSION)
        snapshot=self.recovery_status()
        if snapshot is None or snapshot.session['session_id']!=session_id:
            raise RuntimeError('No matching unfinished session')
        if snapshot.phase=='LEGACY':
            raise RuntimeError('Legacy session supports abandonment only')
        return self._recover(session_id,snapshot.phase)

    def recover_ready(self, session_id):
        return self._recover(session_id, 'READY')

    def recover_spin(self, session_id):
        return self._recover(session_id, 'SPINNING')

    def recover_timer(self, session_id):
        return self._recover(session_id, 'RESPONDING')

    def recover_voting(self, session_id):
        return self._recover(session_id, 'VOTING')

    def recover_completed(self, session_id):
        return self._recover(session_id, 'ROUND_COMPLETE')

    def _recover(self, session_id, expected_phase):
        """Explicit programmatic recovery; UI integration follows in M6.6.9."""
        self._require(Phase.NO_SESSION)
        if self.session_store is None or self.unfinished_session is None or self.unfinished_session[0]!=session_id:
            raise RuntimeError('No matching unfinished session')
        from database.recovery import read_snapshot
        from database.startup import load_recovered
        database=self.session_store.database
        snapshot=read_snapshot(database.engine.url.database)
        if snapshot is None or snapshot.session['session_id']!=session_id or snapshot.phase!=expected_phase:
            raise RuntimeError(f'Only {expected_phase} sessions can be recovered by this command')
        data=load_recovered(database,snapshot)
        session=snapshot.session
        runtime=snapshot.runtime
        # Prepare all values before changing controller or store context.
        changes=dict(phase=Phase.READY,class_name=session['class_name_snapshot'],
            period=session['period_snapshot'],round_number=session['next_round_number'],
            scores=tuple((p['display_name'],p['total_score']) for p in snapshot.leaderboard),
            present=tuple(p['display_name_snapshot'] for p in snapshot.participants if p['present']),
            truth_sectors=runtime['truth_sectors'],truth_duration=runtime['truth_seconds'],
            dare_duration=runtime['dare_seconds'],override_dare_duration=bool(runtime['override_dare']),
            selection=None,student_revealed=False,round_labels=(),timer=None,
            round_score=None,round_votes=None,draft_votes=(0,0,0))
        from database.recovery import restore_selection
        selections=[]
        for historical in snapshot.rounds:
            selected=restore_selection(data,historical.record)
            selections.append(selected)
            if not session['repeat_questions'] and historical.record['revealed_at'] is not None:
                data.randomizer.mark_revealed(selected)
        round_id=None
        timer=None
        expired_phase=None
        if expected_phase in ('SPINNING','RESPONDING','VOTING'):
            row=snapshot.rounds[-1].record
            selection=selections[-1]
            round_id=row['round_id']
            now=self.wall_clock()
            phase=Phase.QUESTION_REVEALED
            if expected_phase=='SPINNING':
                duration=row['effective_seconds']
                timer=Countdown(duration,self.clock()+duration)
            elif expected_phase=='VOTING':
                phase=Phase.VOTING
                timer=Countdown(row['timer_total_seconds'],None,0,True)
                changes['draft_votes']=tuple(row[k] for k in ('draft_up_count','draft_neutral_count','draft_down_count'))
            else:
                total=row['timer_total_seconds']
                if row['paused_remaining_seconds'] is not None:
                    timer=Countdown(total,None,row['paused_remaining_seconds'])
                else:
                    remaining=(datetime.fromisoformat(row['timer_deadline_utc'])-now).total_seconds()
                    if remaining>0:
                        timer=Countdown(total,self.clock()+min(total,remaining))
                    else:
                        timer=Countdown(total,None,0,True)
                        expired_phase='GHOST_COMPLETE' if selection.is_ghost else 'VOTING'
                        phase=Phase.ROUND_COMPLETE if selection.is_ghost else Phase.VOTING
            changes.update(phase=phase,round_number=row['round_number'],
                selection=selection,student_revealed=True,timer=timer,
                round_labels=tuple(json.loads(row['wheel_labels_json'])))
            if expected_phase=='SPINNING' and not session['repeat_questions']:
                data.randomizer.mark_revealed(selection)
        elif expected_phase=='ROUND_COMPLETE':
            historical=snapshot.rounds[-1]
            row=historical.record
            round_id=row['round_id']
            changes.update(phase=Phase.ROUND_COMPLETE,round_number=row['round_number'])
            # SKIPPED cannot distinguish abort from skip-scoring; use neutral completion.
            if row['phase']!='SKIPPED':
                changes.update(selection=selections[-1],student_revealed=True,
                    round_labels=tuple(json.loads(row['wheel_labels_json'])))
            if row['phase']=='SCORED':
                vote=historical.vote
                changes.update(round_score=vote['score_delta'],round_votes=tuple(vote[k] for k in ('up_count','neutral_count','down_count')))
            elif row['phase']=='GHOST_COMPLETE':
                changes['timer']=Countdown(row['timer_total_seconds'],None,0,True)
        if read_snapshot(database.engine.url.database)!=snapshot:
            raise RuntimeError('Recovery snapshot changed; retry')
        if expected_phase=='SPINNING':
            self.session_store.save_timer(round_id,timer.total,
                (now+timedelta(seconds=timer.total)).isoformat(),None,revealed_at=now.isoformat())
        if expired_phase is not None:
            self.session_store.transition_round(round_id,expired_phase)
        self._startup_context=(self.session_store.master_data,self.randomizer,self.repeat_questions,
            self.state.truth_sectors,self.state.truth_duration,self.state.dare_duration,self.state.override_dare_duration)
        self._use_master_data(data)
        self.repeat_questions=bool(session['repeat_questions'])
        self.session_id=session_id
        self.round_id=round_id
        self.unfinished_session=None
        self._publish(**changes)
        if timer is not None and timer.deadline is not None:
            self.schedule(max(0,timer.deadline-self.clock()),lambda: self._expire(timer))

    def _use_master_data(self,data):
        self.master_data=data
        self.session_store.master_data=data
        self.randomizer=data.randomizer if data else None
        self.loaded_truth_bank=data.truth if data else None
        self.loaded_dare_bank=data.dare if data else None

    def start_selected(self, *, preferences=None):
        """Start with explicit or saved selections; publish context only after commit."""
        self._require(Phase.NO_SESSION)
        if self.session_store is None:
            raise RuntimeError('Persistent session store required')
        self.unfinished_session=self.session_store.unfinished()
        if self.unfinished_session is not None:
            self._publish()
            raise RuntimeError('An unfinished persistent session exists; recover or abandon it first')
        from database.startup import load_selected
        data=load_selected(self.session_store.database,preferences=preferences)
        key,name,period=self.session_store.start(None,None,self.state,self.repeat_questions,
                                                selected_data=data)
        self._use_master_data(data)
        self.session_id=key
        self.randomizer.reset_questions()
        self._publish(phase=Phase.READY,class_name=name,period=period,
            scores=tuple((s,0) for s in self.randomizer.students),round_number=1,
            selection=None,present=self.randomizer.students,round_labels=(),timer=None,
            student_revealed=False,round_score=None,round_votes=None,draft_votes=(0,0,0))

    def start(self, class_name, period):
        self._require(Phase.NO_SESSION)
        if self.randomizer is None:
            raise ValueError('Select a classroom and both question banks')
        if not class_name.strip() or not period.strip():
            raise ValueError('Class and period required')
        if self.session_store is not None:
            self.unfinished_session = self.session_store.unfinished()
            if self.unfinished_session is not None:
                self._publish()
                raise RuntimeError('An unfinished persistent session exists; abandon it first')
            self.session_id = self.session_store.start(class_name.strip(),period.strip(),self.state,self.repeat_questions)
        self.randomizer.reset_questions()
        self._publish(phase=Phase.READY, class_name=class_name.strip(), period=period.strip(), scores=tuple((s,0) for s in self.randomizer.students), round_number=1, selection=None, present=self.randomizer.students, round_labels=(), timer=None, round_score=None, round_votes=None, draft_votes=(0,0,0))

    def configure(self, n):
        self._require(Phase.NO_SESSION, Phase.READY)
        mode_labels(n)
        if n != self.state.truth_sectors:
            if self.session_store is not None and self.session_id is not None:
                self.session_store.save_configuration(self.session_id,truth_sectors=n)
            elif self.settings_store is not None:
                self.settings_store.save(truth_sectors=n)
            self._publish(truth_sectors=n)

    def configure_repetition(self, repeat):
        self._require(Phase.NO_SESSION)
        if type(repeat) is not bool:
            raise ValueError('Repeat questions must be boolean')
        if self.settings_store is not None:
            self.settings_store.save(repeat_questions=int(repeat))
        self.repeat_questions = repeat
        self._publish()

    def configure_timers(self, truth_minutes, dare_minutes, override=False):
        self._require(Phase.NO_SESSION, Phase.READY, Phase.ROUND_COMPLETE)
        truth = duration_seconds(truth_minutes)
        dare = duration_seconds(dare_minutes)
        if truth is None or dare is None or type(override) is not bool:
            raise ValueError("Both durations and a boolean override are required")
        if (truth, dare, override) != (self.state.truth_duration, self.state.dare_duration, self.state.override_dare_duration):
            if self.session_store is not None and self.session_id is not None:
                self.session_store.save_configuration(self.session_id,truth_seconds=truth,dare_seconds=dare,override_dare=int(override))
            elif self.settings_store is not None:
                self.settings_store.save(truth_seconds=truth, dare_seconds=dare, override_dare=int(override))
            self._publish(truth_duration=truth, dare_duration=dare, override_dare_duration=override)

    def response_duration(self, selection):
        return self.response_config(selection)[0]

    def response_config(self, selection):
        if selection.mode == "Truth":
            return self.state.truth_duration, "TRUTH_GLOBAL"
        if not self.state.override_dare_duration:
            question_time = duration_seconds(getattr(selection.question, "time_minutes", None))
            if question_time is not None:
                return question_time, "QUESTION"
            loaded = getattr(self, "loaded_dare_bank", None)
            if loaded is not None:
                bank_time = duration_seconds(loaded.bank.default_time_minutes)
                if bank_time is not None:
                    return bank_time, "BANK_DEFAULT"
        return self.state.dare_duration, "OVERRIDE" if self.state.override_dare_duration else "DARE_GLOBAL"

    def set_present(self, students):
        self._require(Phase.READY, Phase.SPINNING, Phase.QUESTION_REVEALED, Phase.RESPONDING, Phase.VOTING, Phase.ROUND_COMPLETE)
        students = tuple(students)
        if len(set(students)) != len(students) or not set(students) <= set(self.randomizer.students):
            raise ValueError("Invalid attendance")
        present = tuple(s for s in self.randomizer.students if s in students)
        if present != self.state.present:
            if self.session_store is not None:
                ids=tuple(key for name,key in zip(self.randomizer.students,
                    self.session_store.master_data.student_ids) if name in present)
                self.session_store.set_present(self.session_id,ids)
            self._publish(present=present)

    def abort(self):
        self._require(Phase.SPINNING, Phase.QUESTION_REVEALED, Phase.RESPONDING, Phase.VOTING)
        if self.session_store is not None:
            self.session_store.transition_round(self.round_id,'SKIPPED')
        self._publish(phase=Phase.ROUND_COMPLETE, selection=None, student_revealed=False, round_labels=(), timer=None, round_score=None, round_votes=None, draft_votes=(0,0,0))

    def spin(self):
        self._require(Phase.READY)
        selection = self.randomizer.select(self.state.truth_sectors, present=self.state.present, repeat_questions=self.repeat_questions)
        number = self.state.round_number
        if self.session_store is not None:
            seconds,source=self.response_config(selection)
            self.round_id=self.session_store.create_round(self.session_id,self.state,selection,seconds,source)
        self._publish(phase=Phase.SPINNING, selection=selection, student_revealed=False, round_number=number, started=self.clock(), round_labels=self.state.wheel_labels)
        self.schedule(DURATIONS[0], lambda: self._student_stop(number, selection))
        self.schedule(max(DURATIONS), lambda: self._reveal(number, selection))

    def _student_stop(self, number, selection):
        if self.state.phase == Phase.SPINNING and self.state.round_number == number and self.state.selection is selection:
            self._publish(student_revealed=True)

    def _reveal(self, number, selection):
        if self.state.phase == Phase.SPINNING and self.state.round_number == number and self.state.selection is selection:
            duration = self.response_duration(selection)
            timer = Countdown(duration, self.clock()+duration)
            self._persist_timer(timer, reveal=True)
            if not self.repeat_questions:
                self.randomizer.mark_revealed(selection)
            self._set_timer(timer, phase=Phase.QUESTION_REVEALED, student_revealed=True, persisted=True)

    def _persist_timer(self, timer, *, reveal=False):
        if self.session_store is None:
            return
        now = self.wall_clock()
        remaining = timer.remaining(self.clock())
        deadline = None if timer.paused else (now+timedelta(seconds=remaining)).isoformat()
        self.session_store.save_timer(self.round_id, timer.total, deadline,
            remaining if timer.paused else None, revealed_at=now.isoformat() if reveal else None)

    def _set_timer(self, timer, *, persisted=False, **changes):
        if not persisted:
            self._persist_timer(timer)
        self._publish(timer=timer, **changes)
        if timer.deadline is not None:
            self.schedule(max(0, timer.deadline-self.clock()), lambda: self._expire(timer))

    def _expire(self, timer):
        if self.state.timer is not timer or self.state.phase != Phase.QUESTION_REVEALED:
            return
        if timer.remaining(self.clock()) > 0:
            self.schedule(timer.remaining(self.clock()), lambda: self._expire(timer))
            return
        self.end_response()

    def _active_timer(self):
        self._require(Phase.QUESTION_REVEALED)
        timer = self.state.timer
        if timer is None or timer.finished:
            raise RuntimeError("No active countdown")
        return timer

    def pause_timer(self):
        t = self._active_timer()
        if t.paused: raise RuntimeError("Already paused")
        remaining = t.remaining(self.clock())
        if remaining <= 0: return self.end_response()
        self._set_timer(Countdown(t.total, None, remaining))

    def resume_timer(self):
        t = self._active_timer()
        if not t.paused: raise RuntimeError("Not paused")
        self._set_timer(Countdown(t.total, self.clock()+t.frozen))

    def extend_timer(self):
        t = self._active_timer()
        if t.remaining(self.clock()) <= 0: return self.end_response()
        self._set_timer(Countdown(t.total+30, None if t.paused else t.deadline+30, t.frozen+30 if t.paused else 0))

    def end_response(self):
        t = self._active_timer()
        if self.session_store is not None:
            self.session_store.transition_round(self.round_id,'GHOST_COMPLETE' if self.state.selection.is_ghost else 'VOTING')
        self._publish(timer=Countdown(t.total, None, 0, True), phase=Phase.ROUND_COMPLETE if self.state.selection.is_ghost else Phase.VOTING)

    def preview_votes(self, up, neutral, down):
        self._require(Phase.VOTING)
        selection = self.state.selection
        if selection.is_ghost:
            raise ValueError("Ghost cannot receive votes")
        if selection.student not in self.state.present:
            raise ValueError("Selected student is absent; abort round")
        return normalized_score(selection.mode, up, neutral, down, self.state.eligible_voters)

    def set_vote(self, index, count, *, selection=None):
        self._require(Phase.VOTING)
        if selection is not None and selection is not self.state.selection:
            raise RuntimeError('Stale round')
        if type(index) is not int or index not in range(3) or type(count) is not int or count < 0:
            raise ValueError('Invalid vote count')
        counts = list(self.state.draft_votes)
        counts[index] = count
        if tuple(counts) != self.state.draft_votes:
            if self.session_store is not None:
                self.session_store.save_draft(self.round_id,counts)
            self._publish(draft_votes=tuple(counts))

    def evaluate_single_player(self, index, *, selection):
        self._require(Phase.VOTING)
        if selection is not self.state.selection or not self.state.teacher_evaluation:
            raise RuntimeError("Teacher evaluation is not available for this round")
        if type(index) is not int or index not in range(3):
            raise ValueError("Invalid evaluation")
        self.complete_votes(*(int(i == index) for i in range(3)))

    def submit_draft(self, *, selection=None):
        if selection is not None and selection is not self.state.selection:
            raise RuntimeError('Stale round')
        self.complete_votes(*self.state.draft_votes)

    def complete_votes(self, up, neutral, down):
        delta = self.preview_votes(up, neutral, down)
        student = self.state.selection.student
        if self.session_store is not None:
            scores = self.session_store.score_round(self.round_id,self.state,(up,neutral,down),delta)
        else:
            scores = tuple((s,v+delta if s==student else v) for s,v in self.state.scores)
        self._publish(phase=Phase.ROUND_COMPLETE, timer=None, round_score=delta,
                      round_votes=(up, neutral, down), draft_votes=(0,0,0), scores=scores)

    def skip_scoring(self):
        self._require(Phase.VOTING)
        if self.session_store is not None:
            self.session_store.transition_round(self.round_id,'SKIPPED')
        self._publish(phase=Phase.ROUND_COMPLETE, timer=None, round_score=None, round_votes=None, draft_votes=(0,0,0))

    def advance(self):
        self._require(Phase.ROUND_COMPLETE)
        if self.session_store is not None:
            self.session_store.acknowledge_round(self.session_id,self.round_id,self.state.round_number)
        self.round_id=None
        self._publish(phase=Phase.READY, round_number=self.state.round_number+1, selection=None, student_revealed=False, round_labels=(), timer=None, round_score=None, round_votes=None, draft_votes=(0,0,0))

    def end(self):
        self._require(Phase.READY, Phase.ROUND_COMPLETE)
        if self.session_store is not None:
            self.session_store.end(self.session_id)
            self.session_id = None
            self.round_id = None
        settings={}
        if self._startup_context is not None:
            data,randomizer,repeat,n,truth,dare,override=self._startup_context
            self._use_master_data(data)
            self.randomizer=randomizer
            self.repeat_questions=repeat
            # Configuration changes during recovered play are global too.
            if self.settings_store is None:
                settings=dict(truth_sectors=n,truth_duration=truth,dare_duration=dare,override_dare_duration=override)
            self._startup_context=None
        self._publish(**settings,phase=Phase.NO_SESSION, class_name='', period='', scores=(), selection=None, round_number=0, student_revealed=False, present=(), round_labels=(), timer=None, round_score=None, round_votes=None, draft_votes=(0,0,0))
