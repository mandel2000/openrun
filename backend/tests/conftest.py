"""Tests run as user 1 (the admin / single-user owner) unless they switch with tenancy.as_user()."""
import pytest

from app import tenancy

tenancy.set_user(1)


@pytest.fixture(scope="session", autouse=True)
def _admin():
    """User 1 always exists, so any test file can run alone or in any order."""
    from app import auth
    from app.db import init_db
    init_db()
    auth.ensure_admin()
