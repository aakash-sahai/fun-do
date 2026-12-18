"""Reusable subject-independent Prompt, MCQ and FRQ contracts."""
from fundo.core.contracts import (
    Audience, ChallengeOutcome, ChallengeViews, ContractError, ModuleRef,
    OutcomeStatus, SubjectDescriptor, TypeDescriptor,
)
import re

IMAGE_FIELDS = ("question_image", "exemplar_image")
TEACHER_AUDIENCES = {Audience.ADMIN, Audience.PLANNING, Audience.PREPARATION}
_TYPES = ("prompt", "mcq", "frq")


def _editor(projection):
    from fundo.ui.challenge_views import ChallengeEditor
    return ChallengeEditor(projection)


def _render(projection):
    from fundo.ui.challenge_views import render_challenge
    return render_challenge(projection)


def _text(value, name, maximum=8000):
    if not isinstance(value, str) or len(value) > maximum or "\x00" in value:
        raise ContractError(f"{name} must be text of at most {maximum} characters.")


class SharedChallengeType:
    views = ChallengeViews(_editor, _render)

    def __init__(self, kind):
        if kind not in _TYPES:
            raise ContractError("Unknown shared challenge type.")
        self.descriptor = TypeDescriptor(ModuleRef(kind, "1"), kind.upper() if kind != "prompt" else "Prompt")

    def validate_payload(self, payload):
        kind = self.descriptor.ref.key
        allowed = {"prompt", "exemplar", *IMAGE_FIELDS}
        if kind == "mcq":
            allowed |= {"options", "correct_index"}
        if set(payload) - allowed:
            raise ContractError("Unknown fields in challenge payload.")
        _text(payload.get("prompt", ""), "Prompt")
        _text(payload.get("exemplar", ""), "Exemplar")
        for field in IMAGE_FIELDS:
            value = payload.get(field)
            if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)):
                raise ContractError("Invalid image reference.")
        if not payload.get("prompt", "").strip() and not payload.get("question_image"):
            raise ContractError("Provide prompt text or a question image.")
        if kind == "mcq":
            options = payload.get("options")
            if type(options) is not list or not 2 <= len(options) <= 6:
                raise ContractError("MCQ requires 2–6 choices.")
            for value in options:
                _text(value, "Choice", 1000)
                if not value.strip():
                    raise ContractError("Choices cannot be empty.")
            if len({v.strip().casefold() for v in options}) != len(options):
                raise ContractError("MCQ choices must be distinct.")
            index = payload.get("correct_index")
            if type(index) is not int or not 0 <= index < len(options):
                raise ContractError("Select a valid correct choice.")

    def evaluate(self, payload, response):
        if self.descriptor.ref.key != "mcq":
            return ChallengeOutcome(OutcomeStatus.UNASSESSED)
        index = response.get("choice_index")
        if type(index) is not int or not 0 <= index < len(payload["options"]):
            raise ContractError("Invalid MCQ response choice.")
        return ChallengeOutcome(OutcomeStatus.CORRECT if index == payload["correct_index"] else OutcomeStatus.INCORRECT)

    def project(self, payload, context):
        data = {"type": self.descriptor.ref.key, "prompt": payload.get("prompt", ""),
                "question_image": payload.get("question_image")}
        if self.descriptor.ref.key == "mcq":
            data["options"] = list(payload["options"])
        if context.audience in TEACHER_AUDIENCES:
            data["exemplar"] = payload.get("exemplar", "")
            data["exemplar_image"] = payload.get("exemplar_image")
            if self.descriptor.ref.key == "mcq":
                data["correct_index"] = payload["correct_index"]
        return data


def register_shared_challenges(registry):
    modules = tuple(SharedChallengeType(kind) for kind in _TYPES)
    for module in modules:
        registry.register_type(module)
    types = tuple(m.descriptor.ref for m in modules)
    for key, label in (("general", "General"), ("appc", "AP Precalculus"), ("calcbc", "AP Calculus BC")):
        registry.register_subject(SubjectDescriptor(key, label, types))
