"""Explicit, frozen registry. No core imports of concrete instruction modules."""
from fundo.core.contracts import (
    ActivityDescriptor, ActivityViews, ChallengeMetadata, ChallengeOutcome, ChallengeViews,
    ContractError, ModuleRef, SubjectDescriptor, TypeDescriptor, json_object,
)


class ModuleRegistry:
    def __init__(self):
        self._activities = {}
        self._types = {}
        self._subjects = {}
        self._frozen = False

    @property
    def frozen(self):
        return self._frozen

    def _add(self, index, ref, value):
        if self._frozen:
            raise ContractError("Registry is frozen.")
        if ref in index:
            raise ContractError(f"Duplicate module registration: {ref}.")
        index[ref] = value

    @staticmethod
    def _methods(module, methods):
        if any(not callable(getattr(module, name, None)) for name in methods):
            raise ContractError("Module does not implement the required contract.")

    def register_activity(self, module):
        if not isinstance(getattr(module, "descriptor", None), ActivityDescriptor):
            raise ContractError("Missing activity descriptor.")
        self._methods(module, ("validate_config", "initialize", "validate_state",
                               "handle_command", "project", "interpret_outcome"))
        if not isinstance(getattr(module, "views", None), ActivityViews):
            raise ContractError("Missing activity view factories.")
        self._methods(module.views, ("planning", "preparation", "admin", "live", "student"))
        self._add(self._activities, module.descriptor.ref, module)

    def register_type(self, module):
        if not isinstance(getattr(module, "descriptor", None), TypeDescriptor):
            raise ContractError("Missing challenge type descriptor.")
        self._methods(module, ("validate_payload", "evaluate", "project"))
        if not isinstance(getattr(module, "views", None), ChallengeViews):
            raise ContractError("Missing challenge view factories.")
        self._methods(module.views, ("editor", "renderer"))
        self._add(self._types, module.descriptor.ref, module)

    def register_subject(self, subject):
        if not isinstance(subject, SubjectDescriptor):
            raise ContractError("Missing subject descriptor.")
        self._add(self._subjects, subject.key, subject)

    def freeze(self):
        for subject in self._subjects.values():
            for ref in subject.types:
                if ref not in self._types:
                    raise ContractError(f"Subject {subject.key} references missing type {ref}.")
        for module in self._activities.values():
            for ref in module.descriptor.challenge_types:
                if ref not in self._types:
                    raise ContractError(f"Activity {module.descriptor.ref} references missing type {ref}.")
        self._frozen = True
        return self

    def _require_frozen(self):
        if not self._frozen:
            raise ContractError("Freeze registry before use.")

    def activity(self, ref: ModuleRef):
        self._require_frozen()
        try:
            return self._activities[ref]
        except KeyError as exc:
            raise ContractError(f"Unknown activity version: {ref}.") from exc

    def challenge(self, subject: str, ref: ModuleRef):
        self._require_frozen()
        if subject not in self._subjects or ref not in self._subjects[subject].types:
            raise ContractError(f"Unknown subject/type combination: {subject}.{ref.key} {ref.version}.")
        return self._types[ref]

    def validate_challenge(self, metadata: ChallengeMetadata, payload, activity=None):
        module = self.challenge(metadata.subject, metadata.type_ref)
        if activity is not None and metadata.type_ref not in self.activity(activity).descriptor.challenge_types:
            raise ContractError("Activity does not support this challenge type version.")
        cleaned = json_object(payload)
        module.validate_payload(json_object(cleaned))
        return cleaned

    def evaluate(self, metadata, payload, response):
        payload = self.validate_challenge(metadata, payload)
        outcome = self.challenge(metadata.subject, metadata.type_ref).evaluate(payload, json_object(response))
        if not isinstance(outcome, ChallengeOutcome):
            raise ContractError("Module must return a typed challenge outcome.")
        return ChallengeOutcome(outcome.status, outcome.evidence)

    def challenge_view(self, metadata, payload, context):
        payload = self.validate_challenge(metadata, payload)
        module = self.challenge(metadata.subject, metadata.type_ref)
        return json_object(module.project(payload, context))

    def build_challenge_view(self, metadata, payload, context):
        projection = self.challenge_view(metadata, payload, context)
        module = self.challenge(metadata.subject, metadata.type_ref)
        from fundo.core.contracts import Audience
        factory = module.views.editor if context.audience == Audience.PLANNING else module.views.renderer
        return factory(projection)

    def catalog(self):
        """Public descriptors only; no registered payloads, solutions or student data."""
        self._require_frozen()
        return {
            "activities": tuple(self._activities[ref].descriptor for ref in sorted(self._activities)),
            "types": tuple(self._types[ref].descriptor for ref in sorted(self._types)),
            "subjects": tuple(self._subjects[ref] for ref in sorted(self._subjects)),
        }


def build_registry(*registrars):
    """Composition root supplies registration functions; core has no module branches."""
    registry = ModuleRegistry()
    for register in registrars:
        register(registry)
    return registry.freeze()
