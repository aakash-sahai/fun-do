"""Storage-level protections for immutable published content and asset bytes."""
CONTENT_TABLES = {"challenge_bank", "bank_version", "content_asset", "challenge_item"}
CONTENT_TRIGGERS = (
    """CREATE TRIGGER IF NOT EXISTS protect_published_insert BEFORE INSERT ON challenge_item
       WHEN (SELECT state FROM bank_version WHERE id=NEW.version_id)='PUBLISHED'
       BEGIN SELECT RAISE(ABORT, 'Published content is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS protect_published_update BEFORE UPDATE ON challenge_item
       WHEN (SELECT state FROM bank_version WHERE id=OLD.version_id)='PUBLISHED'
         OR (SELECT state FROM bank_version WHERE id=NEW.version_id)='PUBLISHED'
       BEGIN SELECT RAISE(ABORT, 'Published content is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS protect_published_delete BEFORE DELETE ON challenge_item
       WHEN (SELECT state FROM bank_version WHERE id=OLD.version_id)='PUBLISHED'
       BEGIN SELECT RAISE(ABORT, 'Published content is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS protect_published_version BEFORE UPDATE ON bank_version
       WHEN OLD.state='PUBLISHED' AND (NEW.state<>OLD.state OR NEW.id<>OLD.id OR
         NEW.bank_id<>OLD.bank_id OR NEW.number<>OLD.number OR NEW.revision<>OLD.revision OR
         NEW.created_at<>OLD.created_at OR NEW.published_at IS NOT OLD.published_at)
       BEGIN SELECT RAISE(ABORT, 'Published version is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS protect_published_version_delete BEFORE DELETE ON bank_version
       WHEN OLD.state='PUBLISHED'
       BEGIN SELECT RAISE(ABORT, 'Published version is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS protect_asset_update BEFORE UPDATE ON content_asset
       BEGIN SELECT RAISE(ABORT, 'Content asset is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS protect_asset_delete BEFORE DELETE ON content_asset
       BEGIN SELECT RAISE(ABORT, 'Content asset is immutable'); END""",
)
