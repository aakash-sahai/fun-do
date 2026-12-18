"""Shared validation and revision checks for module-owned JSON state."""
import json

from fundo.core.contracts import ChallengeOutcome, Command, ContractError, StateSnapshot, json_object


class RevisionConflict(ContractError):
    """Stale request; refresh authoritative state rather than repeat blindly."""


def validate_snapshot(registry, config, snapshot):
    module = registry.activity(snapshot.ref)
    if snapshot.schema_version != module.descriptor.state_schema_version:
        raise ContractError("Unsupported state schema version; explicit upgrade required.")
    config = json_object(config)
    state = json_object(snapshot.data)
    module.validate_config(json_object(config))
    module.validate_state(json_object(config), json_object(state))
    return module, config, state


def initialize_state(registry, ref, config):
    module = registry.activity(ref)
    cleaned = json_object(config)
    module.validate_config(json_object(cleaned))
    snapshot = StateSnapshot(ref, module.descriptor.state_schema_version, 0,
                             module.initialize(json_object(cleaned)))
    validate_snapshot(registry, cleaned, snapshot)
    return snapshot


def apply_command(registry, config, snapshot, command, actor):
    if command.expected_revision != snapshot.revision:
        raise RevisionConflict("Stale activity revision. Refresh and try again.")
    module, config, state = validate_snapshot(registry, config, snapshot)
    detached = Command(command.kind, command.expected_revision, command.payload, command.command_id)
    result = json_object(module.handle_command(json_object(config), json_object(state), detached, actor))
    module.validate_state(json_object(config), json_object(result))
    return _next_snapshot(snapshot, state, result)


def _next_snapshot(snapshot, state, result):
    changed = json.dumps(result, sort_keys=True) != json.dumps(state, sort_keys=True)
    return StateSnapshot(snapshot.ref, snapshot.schema_version, snapshot.revision + int(changed), result)


def apply_outcome(registry, config, snapshot, outcome, actor, expected_revision):
    """Translate an assessed challenge to a candidate module state, not an award.

    Future round orchestration commits this with the reward/attempt transaction.
    """
    if type(expected_revision) is not int or expected_revision != snapshot.revision:
        raise RevisionConflict("Stale activity revision. Refresh and try again.")
    if not isinstance(outcome, ChallengeOutcome):
        raise ContractError("Expected a typed challenge outcome.")
    module, config, state = validate_snapshot(registry, config, snapshot)
    detached = ChallengeOutcome(outcome.status, outcome.evidence)
    result = json_object(module.interpret_outcome(json_object(config), json_object(state), detached, actor))
    module.validate_state(json_object(config), json_object(result))
    return _next_snapshot(snapshot, state, result)


def project_activity(registry, config, snapshot, context):
    module, config, state = validate_snapshot(registry, config, snapshot)
    projection = json_object(module.project(config, state, context))
    return projection


def build_activity_view(registry, config, snapshot, context):
    projection = project_activity(registry, config, snapshot, context)
    return registry.activity(snapshot.ref).views.factory(context.audience)(projection)
