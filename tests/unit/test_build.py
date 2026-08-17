from roadguard import __version__
from roadguard.build import BUILD_IDENTITY_SCHEMA_VERSION, build_identity


def test_build_identity_is_stable_for_unchanged_sources() -> None:
    first = build_identity()
    second = build_identity()

    assert first == second
    assert first["schema_version"] == BUILD_IDENTITY_SCHEMA_VERSION
    assert first["project_version"] == __version__
    assert len(first["build_identity_sha256"]) == 64
    assert isinstance(first["git_dirty"], (bool, type(None)))
