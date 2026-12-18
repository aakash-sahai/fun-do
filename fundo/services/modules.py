"""Composition of registered extensions and shared command infrastructure."""
from dataclasses import dataclass

from fundo.core.registry import ModuleRegistry, build_registry
from fundo.services.activity_commands import ActivityCommandService


@dataclass(frozen=True)
class ModuleServices:
    registry: ModuleRegistry
    commands: ActivityCommandService


def build_module_services(db, connections, audit, *registrars):
    registry = build_registry(*registrars)
    return ModuleServices(registry, ActivityCommandService(db, registry, connections, audit))
