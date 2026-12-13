"""Serialized management writes; active sessions include pending recovery."""
from contextlib import contextmanager

class ManagementLocked(RuntimeError):
    """Master data cannot change while a persistent session is active."""

def require_management_unlocked(tx):
    if hasattr(tx.models,'BankCatalog') and tx.list(tx.models.GameSession,filters={'status':'ACTIVE'}):
        raise ManagementLocked('Management changes are locked during an active session')

@contextmanager
def management_transaction(database):
    """Reserve the v4 writer before checking the persistent session lock."""
    with database.transaction(immediate=hasattr(database.models,'BankCatalog')) as tx:
        require_management_unlocked(tx)
        yield tx
