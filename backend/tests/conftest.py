"""Tests run as user 1 (the admin / single-user owner) unless they switch with tenancy.as_user()."""
import os
import tempfile

import pytest

# always throwaway data, set before anything imports the app: never the real database or Garmin session
_tmp = tempfile.mkdtemp()
os.environ.update(OPENRUN_DB=os.path.join(_tmp, "tests.db"), OPENRUN_DATA=_tmp, OPENRUN_GARMIN_TOKENS=os.path.join(_tmp, "garmin"))

from app import auth, tenancy  # noqa: E402

auth.LOCAL_NAMES.add("testserver")  # the name TestClient uses

tenancy.set_user(1)


@pytest.fixture(scope="session", autouse=True)
def _admin():
    """User 1 always exists, so any test file can run alone or in any order."""
    from app import auth
    from app.db import init_db
    init_db()
    auth.ensure_admin()
