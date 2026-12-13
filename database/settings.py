"""Persistent application settings; no gameplay state is stored here."""
class SettingsStore:
    def __init__(self, database):
        self.database = database

    def load(self):
        with self.database.transaction() as tx:
            row = tx.require(self.database.models.AppSettings, 1)
            return dict(truth_duration=row.truth_seconds,
                        dare_duration=row.dare_seconds,
                        override_dare_duration=bool(row.override_dare),
                        truth_sectors=row.truth_sectors)

    def repeat_questions(self):
        with self.database.transaction() as tx:
            return bool(tx.require(tx.models.AppSettings,1).repeat_questions)

    def save(self, **changes):
        allowed = {'truth_seconds','dare_seconds','override_dare','truth_sectors',
                   'repeat_students','repeat_questions'}
        if not changes.keys() <= allowed:
            raise ValueError('Unknown setting')
        with self.database.transaction() as tx:
            tx.update(self.database.models.AppSettings, 1, **changes)
