"""Read-only bootstrap health projection; no student information."""

from dataclasses import dataclass
from pathlib import Path

from fundo.database.store import verify_database


@dataclass(frozen=True)
class FoundationStatus:
    schema_version: int


def get_foundation_status(path: Path) -> FoundationStatus:
    return FoundationStatus(schema_version=verify_database(path))
