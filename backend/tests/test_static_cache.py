import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.mark.skipif(not (main.DIST / "assets").exists(), reason="frontend not built")
def test_hashed_files_are_cached_and_the_page_is_not():
    c = TestClient(main.app)
    js = next((main.DIST / "assets").glob("*.js")).name
    assert "immutable" in c.get(f"/assets/{js}").headers["cache-control"]
    assert "immutable" not in c.get("/assets/missing.js").headers.get("cache-control", "")
    for url in ("/", "/sw.js"):
        assert c.get(url).headers["cache-control"] == "no-cache"
