#!/usr/bin/env python3
"""Versions and changelog of OpenRun (standard library only).

  python scripts/release.py check [--tag v0.3.0]   versions agree and the changelog is in order (CI)
  python scripts/release.py prepare 0.3.0          Unreleased → 0.3.0 with today's date, version bumped everywhere
  python scripts/release.py notes 0.3.0            that version's section, for the GitHub release

The steps around it are in CONTRIBUTING.md › Releases.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/mandel2000/openrun"
SEMVER = r"\d+\.\d+\.\d+"


class ReleaseError(SystemExit):
    def __init__(self, *problems: str) -> None:
        super().__init__("\n".join(f"✗ {p}" for p in problems))


def versions(root: Path) -> dict[str, str]:
    lock = json.loads((root / "frontend/package-lock.json").read_text())
    return {
        "backend/pyproject.toml": re.search(r'^version = "(.+?)"', (root / "backend/pyproject.toml").read_text(), re.M)[1],
        "backend/uv.lock": re.search(r'name = "openrun"\nversion = "(.+?)"', (root / "backend/uv.lock").read_text())[1],
        "frontend/package.json": json.loads((root / "frontend/package.json").read_text())["version"],
        "frontend/package-lock.json": lock["version"],
        "frontend/package-lock.json (packages)": lock["packages"][""]["version"],
    }


def sections(text: str) -> dict[str, tuple[str, str]]:
    """{version or "Unreleased": (date, body)} in the order of the file."""
    text = re.split(r"^\[Unreleased\]: ", text, flags=re.M)[0]
    parts = re.split(r"^## \[(.+?)\](?: - (\S+))?[ \t]*\n", text, flags=re.M)[1:]
    names = parts[::3]
    if len(set(names)) != len(names):
        raise ReleaseError("CHANGELOG.md: the same version appears twice")
    return {n: (d or "", b.strip()) for n, d, b in zip(names, parts[1::3], parts[2::3], strict=True)}


def has_items(body: str) -> bool:
    return bool(re.search(r"^- \S", body, re.M))


def check(root: Path, tag: str | None = None) -> str:
    problems = []
    found = versions(root)
    version = found["backend/pyproject.toml"]
    if len(set(found.values())) > 1:
        problems.append("versions differ: " + ", ".join(f"{k} {v}" for k, v in found.items()))
    text = (root / "CHANGELOG.md").read_text()
    log = sections(text)
    if next(iter(log), None) != "Unreleased":
        problems.append("CHANGELOG.md must start with an [Unreleased] section")
    released = [v for v in log if v != "Unreleased"]
    order = [tuple(map(int, v.split("."))) if re.fullmatch(SEMVER, v) else () for v in released]
    if order != sorted(order, reverse=True) or () in order:
        problems.append("CHANGELOG.md: versions must be X.Y.Z, newest first")
    if not released or released[0] != version:
        problems.append(f"CHANGELOG.md: the latest version should be {version}, found {released[0] if released else 'none'}")
    for v in released:
        date, body = log[v]
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
            problems.append(f"CHANGELOG.md: {v} has no date")
        if not has_items(body):
            problems.append(f"CHANGELOG.md: {v} is empty")
        if f"\n[{v}]: " not in text:
            problems.append(f"CHANGELOG.md: {v} has no link at the end of the file")
    if f"[Unreleased]: {REPO}/compare/v{version}...HEAD" not in text:
        problems.append(f"CHANGELOG.md: the [Unreleased] link should compare with v{version}")
    if tag is not None and tag != f"v{version}":
        problems.append(f"the tag {tag} does not match the version {version}")
    if tag is not None and has_items(log.get("Unreleased", ("", ""))[1]):
        problems.append("CHANGELOG.md: a release can't leave items under [Unreleased]")
    if problems:
        raise ReleaseError(*problems)
    return version


def notes(root: Path, version: str) -> str:
    body = sections((root / "CHANGELOG.md").read_text()).get(version, ("", ""))[1]
    if not has_items(body):
        raise ReleaseError(f"CHANGELOG.md has nothing for {version}")
    return body


def _replace(path: Path, pattern: str, new: str, count: int = 1) -> None:
    text, n = re.subn(pattern, lambda _: new, path.read_text(), count=count, flags=re.M)
    if n != count:
        raise ReleaseError(f"{path.name}: version not found")
    path.write_text(text)


def prepare(root: Path, version: str, today: dt.date) -> None:
    current = check(root)
    if not re.fullmatch(SEMVER, version) or tuple(map(int, version.split("."))) <= tuple(map(int, current.split("."))):
        raise ReleaseError(f"{version} is not a version after {current}")
    path = root / "CHANGELOG.md"
    if not has_items(sections(path.read_text())["Unreleased"][1]):
        raise ReleaseError("nothing under [Unreleased]: there is nothing to release")
    _replace(path, r"^## \[Unreleased\][ \t]*$", f"## [Unreleased]\n\n## [{version}] - {today.isoformat()}")
    _replace(path, r"^\[Unreleased\]: .*$",
             f"[Unreleased]: {REPO}/compare/v{version}...HEAD\n[{version}]: {REPO}/compare/v{current}...v{version}")
    _replace(root / "backend/pyproject.toml", r'^version = ".+?"', f'version = "{version}"')
    _replace(root / "backend/uv.lock", r'name = "openrun"\nversion = ".+?"', f'name = "openrun"\nversion = "{version}"')
    _replace(root / "frontend/package.json", r'^  "version": ".+?"', f'  "version": "{version}"')
    # the project's version comes first in the lock, before any dependency
    _replace(root / "frontend/package-lock.json", r'"version": ".+?"', f'"version": "{version}"', 2)
    check(root)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("--tag")
    sub.add_parser("prepare").add_argument("version")
    sub.add_parser("notes").add_argument("version")
    a = p.parse_args(argv)
    if a.cmd == "check":
        print(f"✓ version {check(ROOT, a.tag)}")
    elif a.cmd == "prepare":
        prepare(ROOT, a.version, dt.date.today())
        print(f"✓ {a.version} ready: review CHANGELOG.md, then open the chore(release) pull request")
    else:
        print(notes(ROOT, a.version))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
