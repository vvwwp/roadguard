"""Typed errors and their CLI exit-code mapping."""


class RoadGuardError(Exception):
    """Base class for expected user-facing failures."""

    exit_code = 1


class ConfigError(RoadGuardError):
    exit_code = 2


class SourceError(RoadGuardError):
    exit_code = 3


class ContractError(RoadGuardError):
    exit_code = 3


class ReproducibilityError(RoadGuardError):
    exit_code = 4


class StorageError(RoadGuardError):
    exit_code = 5
