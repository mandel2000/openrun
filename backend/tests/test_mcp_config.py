"""The MCP configuration shown in Settings must be usable: no public image exists to download."""
import os
import tempfile

os.environ.setdefault("OPENRUN_DB", os.path.join(tempfile.mkdtemp(), "mcp.db"))

from sqlmodel import Session  # noqa: E402

from app import main  # noqa: E402
from app.db import engine  # noqa: E402


def coach_info():
    with Session(engine) as s:
        return main.coach_info(s)


def test_server_shows_how_to_build_the_image(monkeypatch):
    monkeypatch.setenv("OPENRUN_PUBLIC_URL", "https://run.example.com")
    monkeypatch.delenv("OPENRUN_IMAGE", raising=False)
    mcp = coach_info()["mcp"]
    assert mcp["image"] == "openrun:local" and f"-t {mcp['image']} " in mcp["build"]


def test_own_image_needs_no_build(monkeypatch):
    monkeypatch.setenv("OPENRUN_PUBLIC_URL", "https://run.example.com")
    monkeypatch.setenv("OPENRUN_IMAGE", "registry.example.com/openrun:1")
    mcp = coach_info()["mcp"]
    assert mcp["image"] == "registry.example.com/openrun:1" and mcp["build"] is None
