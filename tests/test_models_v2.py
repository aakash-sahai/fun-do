from contextlib import closing
from pathlib import Path
import sqlite3
import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session
from database.connection import make_engine
from database.models import build_models, Mode

@pytest.fixture
def mapped(tmp_path):
    path=tmp_path/'v2.db'
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(Path('database/schema_v2.sql').read_text())
    engine=make_engine(path)
    try:
        yield engine,build_models(engine)
    finally:
        engine.dispose()

def test_mapping_schema(mapped):
    engine,m=mapped
    inspector=inspect(engine)
    assert len(m.Base.registry.mappers)==16
    for mapper in m.Base.registry.mappers:
        table=mapper.local_table
        assert set(table.columns.keys())=={c['name'] for c in inspector.get_columns(table.name)}
        if table.name!='leaderboard':
            assert set(c.name for c in mapper.primary_key)==set(inspector.get_pk_constraint(table.name)['constrained_columns'])

def test_defaults_and_relationships(mapped):
    engine,m=mapped
    with Session(engine) as session:
        settings=session.get(m.AppSettings,1)
        assert (settings.truth_seconds,settings.dare_seconds,settings.truth_sectors)==(60,180,4)
        session.add_all([m.ClassRoom(class_id=1,class_name='APPC',period='2'),
                         m.Student(student_id=1,display_name='A')])
        session.flush()
        session.add(m.ClassEnrollment(class_id=1,student_id=1))
        session.commit()
        assert session.get(m.ClassRoom,1).enrollments[0].student.display_name=='A'

def test_bank_relationships(mapped):
    engine,m=mapped
    with Session(engine) as session:
        session.add_all([m.QuestionBank(bank_id=1,name='Dare',mode=Mode.DARE.value,external_bank_id='D',subject='Math'),
                         m.Question(question_id=1,code='D1',mode='DARE',question_type='FRQ',prompt='Solve')])
        session.flush()
        session.add(m.QuestionBankItem(bank_id=1,question_id=1,mode='DARE'))
        session.flush()
        session.add(m.QuestionAsset(question_id=1,relative_path='images/a.png',content=b'abc',asset_role='PROMPT_IMAGE'))
        session.commit()
        assert session.get(m.QuestionBank,1).items[0].question.assets[0].content==b'abc'

def test_leaderboard_readonly(mapped):
    engine,m=mapped
    with Session(engine) as session:
        assert session.scalars(select(m.LeaderboardEntry)).all()==[]
        session.add(m.LeaderboardEntry(session_id=1,student_id=1))
        with pytest.raises(RuntimeError,match='read-only'):
            session.flush()
        session.rollback()

def test_wrong_version(tmp_path):
    engine=make_engine(tmp_path/'empty.db')
    try:
        with pytest.raises(RuntimeError,match='version 2'):
            build_models(engine)
    finally:
        engine.dispose()
