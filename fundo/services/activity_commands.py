"""Teacher-authorized transactional activity commands.

The existing execution tables retain authoritative JSON and revision. No
classroom lifecycle or gameplay module is introduced by this foundation.
"""
from datetime import date
import threading

from sqlalchemy import text, update

from fundo.core.contracts import ActorContext, ContractError, ModuleRef, StateSnapshot
from fundo.core.types import ActivityState, ExecutionMode, SessionState
from fundo.database.models import ActivityExecution, SessionExecution
from fundo.services.activity_runtime import RevisionConflict, apply_command
from fundo.services.audit import SessionAuditTarget


def execution_audit_target(execution):
    """The Session orchestrator must persist these identity fields at prepare time."""
    try:
        identity = execution.config_json["audit_archive"]
        return SessionAuditTarget(execution.id, date.fromisoformat(identity["date"]),
                                  identity["classroom"], identity["session_name"],
                                  ExecutionMode(execution.mode))
    except (KeyError, ValueError, TypeError) as exc:
        raise ContractError("Missing or invalid frozen Session execution identity.") from exc


class ActivityCommandService:
    """Commands come from a server-resolved connection, never UI-supplied actors."""

    def __init__(self, db, registry, connections, audit):
        self._db = db
        self._registry = registry
        self._connections = connections
        self._audit = audit
        self._lock = threading.RLock()

    def execute(self, connection_id, activity_id, command):
        with self._lock:
            context = self._connections.require_admin(connection_id)
            with self._db.transaction() as tx:
                # Acquire the SQLite write reservation before reading state.
                tx.execute(text("BEGIN IMMEDIATE"))
                activity = tx.get(ActivityExecution, activity_id)
                if activity is None:
                    raise ContractError("Unknown activity execution.")
                session = tx.get(SessionExecution, activity.session_id)
                if session is None or session.state != SessionState.ACTIVE or activity.state != ActivityState.ACTIVE:
                    raise ContractError("Session and activity must both be ACTIVE.")
                mode = ExecutionMode(session.mode)
                ref = ModuleRef(activity.activity_key, activity.module_version)
                if mode not in self._registry.activity(ref).descriptor.execution_modes:
                    raise ContractError("Activity does not support this execution mode.")
                old = StateSnapshot(ref, activity.state_schema_version, activity.revision, activity.state_json)
                actor = ActorContext(context.actor_id, context.actor_role, context.subject_id,
                                     context.origin, mode)
                result = apply_command(self._registry, activity.config_json, old, command, actor)
                if result.revision == old.revision:
                    return result
                target = execution_audit_target(session)
                updated = tx.execute(update(ActivityExecution).where(
                    ActivityExecution.id == activity_id, ActivityExecution.revision == old.revision
                ).values(state_json=result.data, revision=result.revision))
                if updated.rowcount != 1:
                    raise RevisionConflict("Activity revision changed. Refresh and try again.")
            # Commit before append, still inside the coordinator to preserve command order.
            # AuditService handles filesystem errors without rolling back a successful command.
            if self._audit is not None:
                self._audit.record("activity.command_applied", target=target, actor_id=actor.actor_id,
                                   actor_role=actor.actor_role.value, subject_id=actor.subject_id,
                                   origin=actor.origin, activity_id=activity_id,
                                   correlation_id=command.command_id,
                                   before={"revision": old.revision, "state": old.data},
                                   after={"revision": result.revision, "state": result.data,
                                          "command_kind": command.kind})
            return result
