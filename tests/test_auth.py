from src.auth import check_permission, hash_password, verify_password, authenticate_user
from types import SimpleNamespace
from unittest.mock import MagicMock

def _make_session(user):
    query = MagicMock()
    query.filter.return_value.first.return_value = user
    session = MagicMock()
    session.query.return_value = query
    return session

def test_password_hash_and_verify():
    hashed = hash_password("SecretPass123!")
    assert hashed != "SecretPass123!"
    assert not hashed.startswith("$1$")
    assert verify_password("SecretPass123!", hashed)
    assert not verify_password("WrongPass", hashed)

def test_check_permission():
    assert check_permission("admin", ["admin", "librarian"])
    assert not check_permission("reader", ["admin", "librarian"])

def test_authenticate_user_success_wrong_password_and_inactive():
    hashed = hash_password("GoodPass123!")
    active_user = SimpleNamespace(username="librarian", password_hash=hashed, is_active=True)

    assert authenticate_user(_make_session(active_user), "librarian", "GoodPass123!") is active_user
    assert authenticate_user(_make_session(active_user), "librarian", "BadPass") is None

    blocked_user = SimpleNamespace(username="librarian", password_hash=hashed, is_active=False)
    assert authenticate_user(_make_session(blocked_user), "librarian", "GoodPass123!") is None
