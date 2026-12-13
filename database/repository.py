"""Transactional repository for initialized schema v2–v4 databases."""
from contextlib import contextmanager
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from database.models import build_models

class RepositoryError(RuntimeError):
    """Database operation failed."""

class ConstraintViolation(RepositoryError):
    """Database rejected a write."""

class DatabaseUnavailable(RepositoryError):
    """Database operation could not be completed."""

class RecordNotFound(RepositoryError):
    """Requested record does not exist."""

class UnitOfWork:
    """Short-lived repository bound to a single SQLAlchemy session."""
    def __init__(self, session, models):
        self._session = session
        self.models = models

    def _check_model(self, model):
        if model not in {mapper.class_ for mapper in self.models.Base.registry.mappers}:
            raise ValueError('Model does not belong to this database')

    def _writable(self, model):
        self._check_model(model)
        if model is self.models.LeaderboardEntry:
            raise ValueError('Leaderboard is read-only')

    def get(self, model, identity):
        self._check_model(model)
        return self._session.get(model, identity)

    def require(self, model, identity):
        record = self.get(model, identity)
        if record is None:
            raise RecordNotFound(f'{model.__name__}: {identity!r}')
        return record

    def list(self, model, *, filters=None, order_by=()):
        self._check_model(model)
        stmt = select(model).filter_by(**(filters or {}))
        if order_by:
            stmt = stmt.order_by(*order_by)
        return list(self._session.scalars(stmt))

    def add(self, model, **values):
        self._writable(model)
        record = model(**values)
        self._session.add(record)
        self.flush()
        return record

    def update(self, model, identity, **values):
        self._writable(model)
        record = self.require(model, identity)
        columns = model.__table__.columns
        if any(key not in columns or columns[key].primary_key for key in values):
            raise ValueError('Only non-key mapped columns can be updated')
        for key, value in values.items():
            setattr(record, key, value)
        self.flush()
        return record

    def delete(self, model, identity):
        self._writable(model)
        self._session.delete(self.require(model, identity))
        self.flush()

    def flush(self):
        self._session.flush()
        # SQLite triggers can update rows already in the identity map.
        self._session.expire_all()

class Database:
    """Owns an engine supplied by the caller; one registry per instance."""
    def __init__(self, engine):
        self.engine = engine
        self.models = build_models(engine)
        self._sessions = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def transaction(self, *, immediate=False):
        """Commit on normal exit, roll back on any exception.

        ORM objects should be consumed inside this context. Publish external
        state only after the context exits successfully.
        """
        try:
            with self._sessions.begin() as session:
                if immediate:
                    session.connection().exec_driver_sql('BEGIN IMMEDIATE')
                yield UnitOfWork(session, self.models)
        except IntegrityError as exc:
            raise ConstraintViolation(str(exc.orig)) from exc
        except OperationalError as exc:
            raise DatabaseUnavailable(str(exc.orig)) from exc
        except SQLAlchemyError as exc:
            raise RepositoryError('Database operation failed') from exc
