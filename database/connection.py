import sqlite3
from config import DB_PATH

def connect(path=DB_PATH):
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    return conn

def make_engine(path=DB_PATH):
    from sqlalchemy import create_engine, event
    from sqlalchemy.engine import URL
    engine = create_engine(URL.create("sqlite", database=str(path)), connect_args={"timeout": 10})
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, connection_record):
        dbapi_connection.execute("PRAGMA foreign_keys = ON")
    return engine
