"""Schema v2–v4 ORM mappings. SQL DDL remains authoritative; never use create_all."""
from enum import Enum
from sqlalchemy import MetaData, Table, Column, Integer, Text, event
from sqlalchemy.orm import DeclarativeBase, relationship, Session

class Mode(str, Enum):
    TRUTH = 'TRUTH'
    DARE = 'DARE'

class RoundPhase(str, Enum):
    SPINNING = 'SPINNING'
    RESPONDING = 'RESPONDING'
    VOTING = 'VOTING'
    SCORED = 'SCORED'
    SKIPPED = 'SKIPPED'
    VOID = 'VOID'
    GHOST_COMPLETE = 'GHOST_COMPLETE'

class SessionStatus(str, Enum):
    ACTIVE = 'ACTIVE'
    ENDED = 'ENDED'
    ABANDONED = 'ABANDONED'

class EvaluationSource(str, Enum):
    CLASS = 'CLASS'
    TEACHER = 'TEACHER'

class AttendanceStage(str, Enum):
    SELECTION = 'SELECTION'
    EVALUATION = 'EVALUATION'

class TimerSource(str, Enum):
    TRUTH_GLOBAL = 'TRUTH_GLOBAL'
    DARE_GLOBAL = 'DARE_GLOBAL'
    QUESTION = 'QUESTION'
    BANK_DEFAULT = 'BANK_DEFAULT'
    OVERRIDE = 'OVERRIDE'

class QuestionType(str, Enum):
    VERBAL = 'VERBAL'
    MCQ = 'MCQ'
    FRQ = 'FRQ'

class AssetRole(str, Enum):
    PROMPT_IMAGE = 'PROMPT_IMAGE'
    SOLUTION_IMAGE = 'SOLUTION_IMAGE'
    EXEMPLAR = 'EXEMPLAR'
    EXEMPLAR_IMAGE = 'EXEMPLAR_IMAGE'

class Audience(str, Enum):
    PUBLIC = 'PUBLIC'
    ADMIN = 'ADMIN'

def build_models(engine):
    """Reflect an initialized v2–v4 database and return its declarative model registry.

    Call once per engine. Relationships are navigation-only; repository commands
    write explicit foreign keys and control flush ordering around SQL triggers.
    """
    with engine.connect() as conn:
        version = conn.exec_driver_sql('PRAGMA user_version').scalar_one()
        if version not in (2,3,4):
            raise RuntimeError('ORM requires schema version 2, 3 or 4')
    metadata = MetaData()
    metadata.reflect(bind=engine)
    Table('leaderboard', metadata,
          Column('session_id', Integer, primary_key=True),
          Column('student_id', Integer, primary_key=True),
          autoload_with=engine)
    class Base(DeclarativeBase):
        pass
    Base.metadata = metadata
    names = {
        'ClassRoom':'classes', 'Student':'students', 'ClassEnrollment':'class_enrollments',
        'QuestionBank':'question_banks', 'Question':'questions', 'QuestionOption':'question_options',
        'QuestionBankItem':'question_bank_items', 'QuestionAsset':'question_assets',
        'AppSettings':'app_settings', 'GameSession':'game_sessions',
        'SessionParticipant':'session_participants', 'GameRound':'game_rounds',
        'RoundAttendance':'round_attendance', 'RoundVote':'round_votes',
        'ScoreAdjustment':'score_adjustments', 'LeaderboardEntry':'leaderboard',
    }
    if version >= 3:
        names['SessionRuntime'] = 'session_runtime'
    if version == 4:
        names.update(BankCatalog='bank_catalog', SessionPreferences='session_preferences',
                     BankItemOrder='bank_item_order', BankDraft='bank_drafts',
                     DraftQuestion='draft_questions', DraftAsset='draft_assets')
    if version == 4 and 'student_merges' in metadata.tables:
        names['StudentMerge'] = 'student_merges'
    from types import SimpleNamespace
    classes = {name:type(name,(Base,),{'__table__':metadata.tables[table], '__module__':__name__})
               for name,table in names.items()}
    m = SimpleNamespace(Base=Base, **classes)
    def link(source, attr, target, **kwargs):
        setattr(source, attr, relationship(target, viewonly=True, **kwargs))
    link(m.ClassRoom,'enrollments',m.ClassEnrollment)
    link(m.Student,'enrollments',m.ClassEnrollment)
    link(m.ClassEnrollment,'student',m.Student)
    link(m.ClassEnrollment,'classroom',m.ClassRoom)
    link(m.QuestionBank,'items',m.QuestionBankItem)
    link(m.QuestionBankItem,'question',m.Question)
    link(m.Question,'options',m.QuestionOption,order_by=m.QuestionOption.position)
    link(m.Question,'assets',m.QuestionAsset,order_by=m.QuestionAsset.position)
    link(m.GameSession,'classroom',m.ClassRoom)
    link(m.GameSession,'truth_bank',m.QuestionBank,foreign_keys=[m.GameSession.truth_bank_id,m.GameSession.truth_mode])
    link(m.GameSession,'dare_bank',m.QuestionBank,foreign_keys=[m.GameSession.dare_bank_id,m.GameSession.dare_mode])
    link(m.GameSession,'participants',m.SessionParticipant)
    # Round session_id has no direct FK to game_sessions in v2 (Ghost uses NULL student_id).
    link(m.GameSession,'rounds',m.GameRound,
         primaryjoin=m.GameSession.session_id==m.GameRound.session_id,
         foreign_keys=[m.GameRound.session_id],order_by=m.GameRound.round_number)
    link(m.GameRound,'participant',m.SessionParticipant)
    link(m.GameRound,'bank_item',m.QuestionBankItem)
    link(m.GameRound,'attendance',m.RoundAttendance)
    link(m.GameRound,'vote',m.RoundVote,uselist=False)
    link(m.SessionParticipant,'adjustments',m.ScoreAdjustment)
    if version == 4:
        catalog_join = ((m.QuestionBank.external_bank_id == m.BankCatalog.external_bank_id) &
                        (m.QuestionBank.mode == m.BankCatalog.mode))
        link(m.QuestionBank,'catalog',m.BankCatalog,primaryjoin=catalog_join,
             foreign_keys=[m.QuestionBank.external_bank_id,m.QuestionBank.mode],uselist=False)
        link(m.BankCatalog,'versions',m.QuestionBank,primaryjoin=catalog_join,
             foreign_keys=[m.QuestionBank.external_bank_id,m.QuestionBank.mode],
             order_by=m.QuestionBank.bank_version)
        link(m.SessionPreferences,'classroom',m.ClassRoom)
        link(m.SessionPreferences,'truth_catalog',m.BankCatalog,
             foreign_keys=[m.SessionPreferences.truth_external_id,m.SessionPreferences.truth_mode])
        link(m.SessionPreferences,'dare_catalog',m.BankCatalog,
             foreign_keys=[m.SessionPreferences.dare_external_id,m.SessionPreferences.dare_mode])
        link(m.QuestionBankItem,'ordering',m.BankItemOrder,uselist=False)
        link(m.BankItemOrder,'item',m.QuestionBankItem)
        link(m.QuestionBank,'ordered_items',m.BankItemOrder,
             primaryjoin=m.QuestionBank.bank_id==m.BankItemOrder.bank_id,
             foreign_keys=[m.BankItemOrder.bank_id],order_by=m.BankItemOrder.position)
        link(m.BankDraft,'base_bank',m.QuestionBank)
        link(m.BankDraft,'questions',m.DraftQuestion,order_by=m.DraftQuestion.position)
        link(m.BankDraft,'assets',m.DraftAsset,order_by=m.DraftAsset.relative_path)
        link(m.DraftQuestion,'draft',m.BankDraft)
        link(m.DraftAsset,'draft',m.BankDraft)
    @event.listens_for(m.LeaderboardEntry,'before_insert')
    @event.listens_for(m.LeaderboardEntry,'before_update')
    @event.listens_for(m.LeaderboardEntry,'before_delete')
    def readonly(mapper, connection, target):
        raise RuntimeError('Leaderboard is read-only')
    return m
