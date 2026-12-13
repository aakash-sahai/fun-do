"""Resolve persistent master data before constructing the live controller."""
from dataclasses import dataclass
from database.roster import RosterStore
from database.question_banks import QuestionBankStore
from engine.demo_data import STUDENTS
from engine.randomizer import Randomizer

@dataclass(frozen=True)
class StartupData:
    class_id: int
    truth_id: int
    dare_id: int
    randomizer: Randomizer
    truth: object
    dare: object
    student_ids: tuple[int,...]

def load_startup(database, *, truth_bank_id=None, dare_bank_id=None,
                 truth_package=None, dare_package=None):
    roster=RosterStore(database)
    banks=QuestionBankStore(database)
    active=False
    if hasattr(database.models,'BankCatalog'):
        with database.transaction() as tx:
            active=bool(tx.list(tx.models.GameSession,filters={'status':'ACTIVE'}))
            if active and (truth_package is not None or dare_package is not None):
                raise RuntimeError('Bank imports are locked during an active session')
    class_id=roster.seed_demo(STUDENTS)
    if active:
        truth_id=banks.current_id('__builtin_truth__','TRUTH')
        dare_id=banks.current_id('__builtin_dare__','DARE')
    else:
        truth_id,dare_id=banks.seed_builtin()
    if truth_package is not None:
        truth_id=banks.import_truth(truth_package)
    elif truth_bank_id is not None:
        truth_id=banks.current_id(truth_bank_id,'TRUTH')
    if dare_package is not None:
        dare_id=banks.import_package(dare_package)
    elif dare_bank_id is not None:
        dare_id=banks.current_id(dare_bank_id,'DARE')
    if truth_id is None or dare_id is None:
        raise ValueError('Selected question bank not found or inactive')
    truth=banks.loaded_bank(truth_id)
    dare=banks.loaded_bank(dare_id)
    students=roster.roster(class_id)
    randomizer=Randomizer(tuple(s.display_name for s in students),truth.bank.questions,dare.bank.questions)
    return StartupData(class_id,truth_id,dare_id,randomizer,truth,dare,tuple(s.student_id for s in students))


def load_recovered(database, snapshot):
    """Resolve exact immutable bank versions and the session's roster."""
    session=snapshot.session
    banks=QuestionBankStore(database)
    truth=banks.loaded_bank(session['truth_bank_id'])
    dare=banks.loaded_bank(session['dare_bank_id'])
    participants=snapshot.participants
    randomizer=Randomizer(tuple(p['display_name_snapshot'] for p in participants),
                          truth.bank.questions,dare.bank.questions)
    return StartupData(session['class_id'],session['truth_bank_id'],session['dare_bank_id'],
                       randomizer,truth,dare,tuple(p['student_id'] for p in participants))


class InvalidSessionSelection(ValueError):
    """Explicit session setup is incomplete or no longer eligible."""

def load_selected(database, *, preferences=None):
    """Resolve a coherent read-only snapshot of explicit or saved selections.

    This does not seed demo data, save preferences, or start a session.
    Session start must revalidate the resolved context in its write transaction.
    """
    from database.session_preferences import _row, _record
    with database.transaction() as tx:
        # SQLite legacy transaction mode does not begin on SELECT alone.
        tx._session.connection().exec_driver_sql('BEGIN')
        m=tx.models
        saved=_record(_row(tx))
        p=saved if preferences is None else preferences
        if not p.complete:
            raise InvalidSessionSelection('Select a classroom and both question banks')
        if type(p.class_id) is not int or p.class_id<=0:
            raise InvalidSessionSelection('Invalid classroom identifier')
        classroom=tx.get(m.ClassRoom,p.class_id)
        if classroom is None or not classroom.active:
            raise InvalidSessionSelection('Selected classroom is missing or archived')
        roster=tx.list(m.ClassEnrollment,filters={'class_id':p.class_id,'active':1},
                       order_by=(m.ClassEnrollment.student_id,))
        names=tuple(e.student.display_name for e in roster)
        if len(names)<2:
            raise InvalidSessionSelection('At least two enrolled students are required')
        if len(set(names))!=len(names) or any(not n.strip() for n in names):
            raise InvalidSessionSelection('Classroom display names must be nonempty and unique')
        store=QuestionBankStore(database)
        resolved=[]
        for external_id,mode in ((p.truth_external_id,'TRUTH'),(p.dare_external_id,'DARE')):
            if not isinstance(external_id,str) or not external_id.strip():
                raise InvalidSessionSelection(f'Invalid {mode} bank identifier')
            catalog=tx.get(m.BankCatalog,(external_id,mode))
            if catalog is None or not catalog.active or not catalog.versions:
                raise InvalidSessionSelection(f'Selected {mode} bank is missing, archived or unpublished')
            bank=catalog.versions[-1]
            try:
                loaded=store._loaded_bank(tx,bank)
            except ValueError as exc:
                raise InvalidSessionSelection(f'Invalid {mode} bank: {exc}') from exc
            resolved.append((bank.bank_id,loaded))
        (truth_id,truth),(dare_id,dare)=resolved
        return StartupData(p.class_id,truth_id,dare_id,
            Randomizer(names,truth.bank.questions,dare.bank.questions),
            truth,dare,tuple(e.student_id for e in roster))
