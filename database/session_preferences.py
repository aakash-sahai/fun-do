"""Persistent logical selections for the next session (schema v4)."""
from dataclasses import dataclass
from datetime import datetime, timezone
from database.management import management_transaction

@dataclass(frozen=True)
class SessionPreferences:
    class_id: int | None
    truth_external_id: str | None
    dare_external_id: str | None
    updated_at: str

    @property
    def complete(self):
        return all(v is not None for v in
                   (self.class_id,self.truth_external_id,self.dare_external_id))

def _row(tx):
    if not hasattr(tx.models,'SessionPreferences'):
        raise ValueError('Session preferences require schema v4')
    return tx.require(tx.models.SessionPreferences,1)

def _record(row):
    return SessionPreferences(row.class_id,row.truth_external_id,
                              row.dare_external_id,row.updated_at)

class SessionPreferencesStore:
    def __init__(self,database):
        self.database=database

    def load(self):
        """Return saved selections verbatim, including unset or archived IDs."""
        with self.database.transaction() as tx:
            return _record(_row(tx))

    def save(self,*,class_id,truth_external_id,dare_external_id):
        """Atomically replace all three selections; None explicitly clears a field."""
        with management_transaction(self.database) as tx:
            row=_row(tx)
            m=tx.models
            if class_id is not None:
                if type(class_id) is not int or class_id<=0:
                    raise ValueError('Class identifier must be a positive integer')
                if not tx.require(m.ClassRoom,class_id).active:
                    raise ValueError('Selected classroom is archived')
            for external_id,mode in ((truth_external_id,'TRUTH'),(dare_external_id,'DARE')):
                if external_id is None:
                    continue
                if not isinstance(external_id,str) or not external_id.strip():
                    raise ValueError('Bank identifier must be nonempty text')
                catalog=tx.require(m.BankCatalog,(external_id,mode))
                if not catalog.active or not catalog.versions:
                    raise ValueError('Selected bank is archived or unpublished')
            values=dict(class_id=class_id,truth_external_id=truth_external_id,
                        dare_external_id=dare_external_id)
            if all(getattr(row,k)==v for k,v in values.items()):
                return _record(row)
            return _record(tx.update(m.SessionPreferences,1,**values,
                updated_at=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f')))
