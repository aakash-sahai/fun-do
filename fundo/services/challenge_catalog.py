"""Teacher-authorized versioned challenge catalog and portable JSON packages."""
from dataclasses import asdict, dataclass
import base64
import binascii
import hashlib
import json
import threading
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from fundo.core.contracts import Audience, ChallengeMetadata, ContractError, ModuleRef, ViewContext
from fundo.database.models import BankVersion, ChallengeBank, ChallengeItem, SessionExecution, utc_now
from fundo.services.content_assets import attached_image, hydrate_projection, normalize_image, put_asset

MAX_PACKAGE = 32 * 1024 * 1024
MAX_ITEMS = 500
IMAGE_FIELDS = ("question_image", "exemplar_image")
QUANTITIES = ("solution_bonus", "explanation_bonus", "participation_points", "formative_points")


@dataclass(frozen=True)
class BankRecord:
    id: str
    name: str
    archived: bool
    revision: int


@dataclass(frozen=True)
class VersionRecord:
    id: str
    bank_id: str
    number: int
    state: str
    active: bool
    revision: int
    created_at: str
    published_at: str | None


@dataclass(frozen=True)
class ItemRecord:
    id: str
    version_id: str
    position: int
    metadata: ChallengeMetadata
    payload: dict


@dataclass(frozen=True)
class ImportPreview:
    raw: bytes
    name: str
    titles: tuple[str, ...]


def bank_record(row):
    return BankRecord(row.id, row.name, row.archived, row.revision)


def version_record(row):
    return VersionRecord(row.id, row.bank_id, row.number, row.state, row.active, row.revision,
                         row.created_at, row.published_at)


def clean_name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200 or any(ord(c) < 32 for c in value):
        raise ContractError("Enter a bank name of 1–200 characters.")
    return value.strip()


def encode_metadata(meta):
    data = asdict(meta)
    data["tags"] = list(meta.tags)
    return data


def decode_metadata(data):
    try:
        if not isinstance(data, dict):
            raise ValueError()
        fields = dict(data)
        fields["type_ref"] = ModuleRef(**fields["type_ref"])
        meta = ChallengeMetadata(**fields)
        if len(meta.title) > 200 or len(meta.tags) > 30 or any(len(tag) > 80 for tag in meta.tags):
            raise ValueError()
        if meta.timer_seconds is not None and meta.timer_seconds > 86400:
            raise ValueError()
        if any(getattr(meta, key) > 1_000_000 for key in QUANTITIES):
            raise ValueError()
        return meta
    except (TypeError, KeyError, ValueError) as exc:
        raise ContractError("Invalid challenge metadata: check title, tags, type, timer and rewards.") from exc


def item_record(row):
    return ItemRecord(row.id, row.version_id, row.position, decode_metadata(row.metadata_json), dict(row.payload_json))


def _get(tx, model, identity):
    row = tx.get(model, identity)
    if row is None:
        raise ContractError("Record not found; refresh the catalog.")
    return row


def _event(kind, before=None, after=None):
    def value(record):
        return json.loads(json.dumps(asdict(record))) if record is not None else None
    return kind, value(before), value(after)


class ChallengeCatalog:
    def __init__(self, db, registry, connections, audit=None):
        self.db, self.registry, self.connections, self.audit = db, registry, connections, audit
        self._lock = threading.RLock()

    def _write(self, cid, operation):
        with self._lock:
            context = self.connections.require_admin(cid)
            try:
                with self.db.transaction() as tx:
                    tx.execute(text("BEGIN IMMEDIATE"))
                    if tx.scalar(select(SessionExecution.id).where(SessionExecution.state.in_(("ACTIVE", "RECONFIGURE")))):
                        raise ContractError("Catalog changes are locked during an unfinished classroom execution.")
                    result, events = operation(tx)
                    tx.flush()
            except (IntegrityError, OperationalError) as exc:
                raise ContractError("Catalog database conflict; refresh and review.") from exc
            if self.audit is not None:
                correlation = str(uuid4())
                for kind, before, after in events:
                    self.audit.record(kind, actor_id=context.actor_id, actor_role=context.actor_role.value,
                                      origin=context.origin, correlation_id=correlation, before=before, after=after)
            return result

    def snapshot(self, cid):
        self.connections.require_admin(cid)
        with self.db.transaction() as tx:
            return (tuple(bank_record(r) for r in tx.scalars(select(ChallengeBank).order_by(ChallengeBank.name))),
                    tuple(version_record(r) for r in tx.scalars(select(BankVersion).order_by(BankVersion.number))))

    def items(self, cid, version_id):
        self.connections.require_admin(cid)
        with self.db.transaction() as tx:
            _get(tx, BankVersion, version_id)
            return tuple(item_record(r) for r in self._items(tx, version_id))

    @staticmethod
    def _items(tx, version_id):
        return list(tx.scalars(select(ChallengeItem).where(ChallengeItem.version_id == version_id).order_by(ChallengeItem.position)))

    @staticmethod
    def _new_bank(tx, name):
        if any(row.name.casefold() == name.casefold() for row in tx.scalars(select(ChallengeBank))):
            raise ContractError("A bank with this name already exists, including archived banks.")
        bank = ChallengeBank(name=name)
        tx.add(bank)
        tx.flush()
        version = BankVersion(bank_id=bank.id, number=1)
        tx.add(version)
        tx.flush()
        return bank, version

    def create_bank(self, cid, name):
        def op(tx):
            bank, version = self._new_bank(tx, clean_name(name))
            result = (bank_record(bank), version_record(version))
            return result, [_event("content.bank_created", after=result[0]), _event("content.draft_created", after=result[1])]
        return self._write(cid, op)

    @staticmethod
    def _bank(tx, expected):
        row = _get(tx, ChallengeBank, expected.id)
        if bank_record(row) != expected:
            raise ContractError("Bank changed; refresh and review.")
        return row

    @staticmethod
    def _version(tx, expected, draft=False):
        row = _get(tx, BankVersion, expected.id)
        if version_record(row) != expected:
            raise ContractError("Version changed; refresh and review.")
        bank = _get(tx, ChallengeBank, row.bank_id)
        if bank.archived:
            raise ContractError("Restore the bank before changing it.")
        if draft and row.state != "DRAFT":
            raise ContractError("Published versions are immutable; create a new draft.")
        return row, bank

    def set_archived(self, cid, expected, archived):
        def op(tx):
            if type(archived) is not bool:
                raise ContractError("Expected archive or restore.")
            row = self._bank(tx, expected)
            if row.archived == archived:
                return expected, []
            row.archived, row.revision = archived, row.revision + 1
            result = bank_record(row)
            return result, [_event("content.bank_archived" if archived else "content.bank_restored", expected, result)]
        return self._write(cid, op)

    def create_draft(self, cid, expected_bank, source_version_id):
        def op(tx):
            bank = self._bank(tx, expected_bank)
            if bank.archived:
                raise ContractError("Restore the bank first.")
            versions = list(tx.scalars(select(BankVersion).where(BankVersion.bank_id == bank.id)))
            if any(v.state == "DRAFT" for v in versions):
                raise ContractError("This bank already has a draft.")
            source = _get(tx, BankVersion, source_version_id)
            if source.bank_id != bank.id or source.state != "PUBLISHED":
                raise ContractError("Select a published version of this bank.")
            version = BankVersion(bank_id=bank.id, number=max(v.number for v in versions)+1)
            tx.add(version)
            tx.flush()
            bank.revision += 1
            events = []
            for item in self._items(tx, source.id):
                copy = self._insert(tx, version.id, item.position, decode_metadata(item.metadata_json), dict(item.payload_json))
                events.append(_event("content.item_created", after=item_record(copy)))
            result = version_record(version)
            return result, [_event("content.draft_created", after=result), *events]
        return self._write(cid, op)

    def _validated(self, tx, meta, payload):
        meta = decode_metadata(encode_metadata(meta))
        payload = self.registry.validate_challenge(meta, payload)
        for key in IMAGE_FIELDS:
            if payload.get(key):
                attached_image(tx, payload[key])
        return meta, payload

    @staticmethod
    def _insert(tx, version_id, position, meta, payload):
        row = ChallengeItem(version_id=version_id, position=position, subject=meta.subject,
                            type_key=meta.type_ref.key, type_version=meta.type_ref.version,
                            metadata_json=encode_metadata(meta), payload_json=payload)
        tx.add(row)
        tx.flush()
        return row

    def save_item(self, cid, expected_version, meta, payload, uploads=None, item_id=None):
        def op(tx):
            version, _ = self._version(tx, expected_version, draft=True)
            cleaned = dict(payload)
            for key, raw in (uploads or {}).items():
                if key not in IMAGE_FIELDS:
                    raise ContractError("Unknown image field.")
                cleaned[key] = put_asset(tx, raw)
            validated, cleaned = self._validated(tx, meta, cleaned)
            if item_id is None:
                items = self._items(tx, version.id)
                if len(items) >= MAX_ITEMS:
                    raise ContractError("Bank version is limited to 500 items.")
                row = self._insert(tx, version.id, max((r.position for r in items), default=0)+1, validated, cleaned)
                before = None
            else:
                row = _get(tx, ChallengeItem, item_id)
                if row.version_id != version.id:
                    raise ContractError("Item belongs to a different version.")
                before = item_record(row)
                row.subject, row.type_key, row.type_version = validated.subject, validated.type_ref.key, validated.type_ref.version
                row.metadata_json, row.payload_json = encode_metadata(validated), cleaned
            after = item_record(row)
            if before == after:
                return after, []
            version.revision += 1
            return after, [_event("content.item_created" if before is None else "content.item_edited", before, after)]
        return self._write(cid, op)

    def delete_item(self, cid, expected_version, item_id):
        def op(tx):
            version, _ = self._version(tx, expected_version, draft=True)
            row = _get(tx, ChallengeItem, item_id)
            if row.version_id != version.id:
                raise ContractError("Item belongs to a different version.")
            before = item_record(row)
            tx.delete(row)
            version.revision += 1
            return None, [_event("content.item_deleted", before)]
        return self._write(cid, op)

    @staticmethod
    def _deactivate(tx, bank_id, except_id=None):
        events = []
        for row in tx.scalars(select(BankVersion).where(BankVersion.bank_id == bank_id, BankVersion.active.is_(True))):
            if row.id != except_id:
                before = version_record(row)
                row.active = False
                events.append(_event("content.version_deactivated", before, version_record(row)))
        tx.flush()
        return events

    def publish(self, cid, expected_version, expected_bank):
        def op(tx):
            version, bank = self._version(tx, expected_version, draft=True)
            if bank_record(bank) != expected_bank:
                raise ContractError("Bank changed; refresh and review.")
            items = self._items(tx, version.id)
            if not items:
                raise ContractError("Add at least one challenge before publishing.")
            for row in items:
                self._validated(tx, decode_metadata(row.metadata_json), row.payload_json)
            events = self._deactivate(tx, bank.id)
            version.state, version.active, version.published_at = "PUBLISHED", True, utc_now()
            version.revision += 1
            bank.revision += 1
            result = version_record(version)
            return result, [*events, _event("content.version_published", expected_version, result)]
        return self._write(cid, op)

    def set_active(self, cid, expected_version, expected_bank, active):
        def op(tx):
            version, bank = self._version(tx, expected_version)
            if bank_record(bank) != expected_bank or version.state != "PUBLISHED" or type(active) is not bool:
                raise ContractError("Select a current published version; refresh if needed.")
            if version.active == active:
                return expected_version, []
            events = self._deactivate(tx, bank.id, version.id) if active else []
            version.active = active
            bank.revision += 1
            result = version_record(version)
            return result, [*events, _event("content.version_activated" if active else "content.version_deactivated", expected_version, result)]
        return self._write(cid, op)

    def preview(self, cid, version_id, item_id, audience):
        self.connections.require_admin(cid)
        context = ViewContext(audience, "preview-student" if audience == Audience.STUDENT else None)
        with self.db.transaction() as tx:
            row = _get(tx, ChallengeItem, item_id)
            if row.version_id != version_id:
                raise ContractError("Item belongs to a different version.")
            item = item_record(row)
            projection = self.registry.challenge_view(item.metadata, item.payload, context)
            return item.metadata, hydrate_projection(tx, projection)

    def export_package(self, cid, version_id):
        self.connections.require_admin(cid)
        with self.db.transaction() as tx:
            version = _get(tx, BankVersion, version_id)
            bank = _get(tx, ChallengeBank, version.bank_id)
            items, assets = [], {}
            for row in self._items(tx, version.id):
                items.append({"metadata": row.metadata_json, "payload": row.payload_json})
                for key in IMAGE_FIELDS:
                    digest = row.payload_json.get(key)
                    if digest and digest not in assets:
                        assets[digest] = base64.b64encode(attached_image(tx, digest)).decode("ascii")
            raw = json.dumps({"format": "fundo_bank_v1", "name": bank.name, "items": items, "assets": assets},
                             ensure_ascii=False, allow_nan=False).encode()
            if len(raw) > MAX_PACKAGE:
                raise ContractError("Bank package exceeds 32 MiB.")
            return raw

    def _parse(self, raw):
        if not isinstance(raw, bytes) or not raw or len(raw) > MAX_PACKAGE:
            raise ContractError("Upload a JSON bank package of at most 32 MiB.")
        try:
            data = json.loads(raw)
            if set(data) != {"format", "name", "items", "assets"} or data["format"] != "fundo_bank_v1":
                raise ValueError()
            name = clean_name(data["name"])
            if type(data["items"]) is not list or not 1 <= len(data["items"]) <= MAX_ITEMS or type(data["assets"]) is not dict:
                raise ValueError()
            assets = {}
            for digest, encoded in data["assets"].items():
                image = base64.b64decode(encoded, validate=True)
                if hashlib.sha256(image).hexdigest() != digest:
                    raise ValueError()
                normalize_image(image)
                assets[digest] = image
            items = []
            for entry in data["items"]:
                if set(entry) != {"metadata", "payload"}:
                    raise ValueError()
                meta = decode_metadata(entry["metadata"])
                payload = self.registry.validate_challenge(meta, entry["payload"])
                for key in IMAGE_FIELDS:
                    if payload.get(key) and payload[key] not in assets:
                        raise ValueError()
                items.append((meta, payload))
            return name, items, assets
        except (ValueError, TypeError, KeyError, AttributeError, binascii.Error, RecursionError) as exc:
            raise ContractError("Invalid bank package, challenge metadata, or image assets.") from exc

    def preview_import(self, cid, raw):
        self.connections.require_admin(cid)
        name, items, _ = self._parse(raw)
        return ImportPreview(raw, name, tuple(meta.title for meta, _ in items))

    def commit_import(self, cid, preview, name, confirmed=False):
        def op(tx):
            if confirmed is not True or not isinstance(preview, ImportPreview):
                raise ContractError("Preview and confirm the import first.")
            original, items, assets = self._parse(preview.raw)
            if original != preview.name or tuple(meta.title for meta, _ in items) != preview.titles:
                raise ContractError("Import preview changed; review again.")
            bank, version = self._new_bank(tx, clean_name(name))
            mapping = {digest: put_asset(tx, raw) for digest, raw in assets.items()}
            events = []
            for position, (meta, payload) in enumerate(items, 1):
                for key in IMAGE_FIELDS:
                    if payload.get(key):
                        payload[key] = mapping[payload[key]]
                row = self._insert(tx, version.id, position, meta, payload)
                events.append(_event("content.item_created", after=item_record(row)))
            result = bank_record(bank), version_record(version)
            return result, [_event("content.bank_imported", after=result[0]), _event("content.draft_created", after=result[1]), *events]
        return self._write(cid, op)
