"""Errors exposed by the read-only M6 API."""

from roadguard.errors import RoadGuardError


class ApiNotFoundError(RoadGuardError):
    """The requested persisted resource does not exist."""

    exit_code = 2


class EvidenceUnavailableError(RoadGuardError):
    """A run exists but does not have the requested evidence relationship."""

    exit_code = 2
