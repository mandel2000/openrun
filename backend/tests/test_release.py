"""The release script: one version everywhere and a changelog section for each one."""
import datetime as dt
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release", ROOT / "scripts/release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

FILES = ["CHANGELOG.md", "backend/pyproject.toml", "backend/uv.lock", "frontend/package.json", "frontend/package-lock.json"]
LOG = f"""# Changelog

## [Unreleased]

### Added
- Something new.

## [0.1.0] - 2026-01-02

### Added
- First.

[Unreleased]: {release.REPO}/compare/v0.1.0...HEAD
[0.1.0]: {release.REPO}/releases/tag/v0.1.0
"""


@pytest.fixture
def project(tmp_path):
    """The real files, set to a small changelog and version 0.1.0."""
    for f in FILES:
        (tmp_path / f).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / f, tmp_path / f)
    now = release.versions(tmp_path)["backend/pyproject.toml"]
    for f in FILES[1:]:
        p = tmp_path / f
        p.write_text(p.read_text().replace(f'version = "{now}"', 'version = "0.1.0"', 1) if f != "backend/uv.lock"
                     else p.read_text().replace(f'name = "openrun"\nversion = "{now}"', 'name = "openrun"\nversion = "0.1.0"'))
        if p.suffix == ".json":
            d = json.loads(p.read_text())
            d["version"] = "0.1.0"
            if "packages" in d:
                d["packages"][""]["version"] = "0.1.0"
            p.write_text(json.dumps(d, indent=2))
    (tmp_path / "CHANGELOG.md").write_text(LOG)
    return tmp_path


def test_this_repository_is_in_order():
    from app.version import VERSION
    assert release.check(ROOT) == VERSION


def test_prepare_moves_the_changelog_and_bumps_every_file(project):
    lock = json.loads((project / "frontend/package-lock.json").read_text())
    release.prepare(project, "0.2.0", dt.date(2026, 2, 3))
    assert set(release.versions(project).values()) == {"0.2.0"}
    assert release.check(project, "v0.2.0") == "0.2.0"
    assert release.notes(project, "0.2.0") == "### Added\n- Something new."
    text = (project / "CHANGELOG.md").read_text()
    assert "## [Unreleased]\n\n## [0.2.0] - 2026-02-03\n" in text
    assert f"[0.2.0]: {release.REPO}/compare/v0.1.0...v0.2.0" in text
    # only the project's own version changes, not the dependencies
    after = json.loads((project / "frontend/package-lock.json").read_text())
    lock["version"] = lock["packages"][""]["version"] = "0.2.0"
    assert after == lock


@pytest.mark.parametrize("version", ["0.1.0", "0.0.9", "0.2", "v0.2.0"])
def test_prepare_refuses_a_version_that_is_not_newer(project, version):
    with pytest.raises(release.ReleaseError, match="not a version after"):
        release.prepare(project, version, dt.date(2026, 2, 3))


def test_nothing_to_release(project):
    p = project / "CHANGELOG.md"
    p.write_text(LOG.replace("### Added\n- Something new.\n", ""))
    with pytest.raises(release.ReleaseError, match="nothing to release"):
        release.prepare(project, "0.2.0", dt.date(2026, 2, 3))


@pytest.mark.parametrize("old,new,problem", [
    ("- First.\n", "", "0.1.0 is empty"),
    (" - 2026-01-02", "", "no date"),
    ("[0.1.0]: ", "[x]: ", "no link"),
    ("[0.1.0] - ", "[0.1.1] - ", "should be 0.1.0"),
    ("v0.1.0...HEAD", "v0.0.1...HEAD", "should compare"),
])
def test_check_finds_what_is_missing(project, old, new, problem):
    p = project / "CHANGELOG.md"
    p.write_text(LOG.replace(old, new))
    with pytest.raises(release.ReleaseError, match=problem):
        release.check(project)


def test_versions_must_agree(project):
    p = project / "frontend/package.json"
    p.write_text(p.read_text().replace('"0.1.0"', '"0.1.5"'))
    with pytest.raises(release.ReleaseError, match="versions differ"):
        release.check(project)


def test_tag_must_match_and_leave_nothing_unreleased(project):
    with pytest.raises(release.ReleaseError, match="does not match"):
        release.check(project, "v0.2.0")
    with pytest.raises(release.ReleaseError, match="under \\[Unreleased\\]"):
        release.check(project, "v0.1.0")


def test_running_version_is_public():
    from fastapi.testclient import TestClient

    from app import main
    from app.version import VERSION
    assert TestClient(main.app).get("/api/health").json() == {"ok": True, "version": VERSION}
