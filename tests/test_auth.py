import sqlite3
import time

import pytest

from odiapi.auth import AuthError, AuthStore, hash_password, verify_password
from odiapi.auth import store as store_module


@pytest.fixture()
def store():
    s = AuthStore(":memory:")
    yield s
    s.close()


def test_hash_is_salted_and_verifiable():
    a, b = hash_password("correct horse battery"), hash_password("correct horse battery")
    assert a != b and a.startswith("scrypt$")
    assert verify_password("correct horse battery", a)
    assert not verify_password("wrong password!", a)
    assert not verify_password("x", "not-a-valid-hash")


def test_create_login_and_session(store):
    store.create_user("analyst", "a-long-enough-password")
    token = store.login("analyst", "a-long-enough-password")
    assert store.user_for_token(token) == "analyst"
    store.logout(token)
    assert store.user_for_token(token) is None


def test_wrong_credentials_use_one_message(store):
    store.create_user("analyst", "a-long-enough-password")
    messages = set()
    for user, pw in [("analyst", "bad-bad-bad-bad"), ("nobody", "whatever-whatever")]:
        with pytest.raises(AuthError) as err:
            store.login(user, pw)
        messages.add(str(err.value))
    assert messages == {"invalid username or password"}


def test_password_rules_and_duplicate_user(store):
    with pytest.raises(AuthError):
        store.create_user("analyst", "abc")
    with pytest.raises(AuthError):
        store.create_user("bad name!", "a-long-enough-password")
    store.create_user("Analyst", "a-long-enough-password")
    with pytest.raises(AuthError):
        store.create_user("analyst", "another-long-password")  # case-insensitive unique


def test_throttle_locks_after_repeated_failures(store):
    store.create_user("analyst", "a-long-enough-password")
    for _ in range(store_module.MAX_FAILURES):
        with pytest.raises(AuthError):
            store.login("analyst", "bad-bad-bad-bad", "192.0.2.1")
    with pytest.raises(AuthError) as err:
        store.login("analyst", "a-long-enough-password", "192.0.2.1")
    assert "too many" in str(err.value)
    # another client is not locked out
    assert store.login("analyst", "a-long-enough-password", "192.0.2.2")


def test_expired_session_is_rejected(store, monkeypatch):
    store.create_user("analyst", "a-long-enough-password")
    token = store.login("analyst", "a-long-enough-password")
    real = time.time
    monkeypatch.setattr(store_module.time, "time", lambda: real() + store_module.SESSION_TTL_S + 5)
    assert store.user_for_token(token) is None


def test_tokens_are_stored_hashed_not_in_clear(tmp_path):
    path = tmp_path / "app.db"
    s = AuthStore(path)
    s.create_user("analyst", "a-long-enough-password")
    token = s.login("analyst", "a-long-enough-password")
    s.close()
    raw = sqlite3.connect(path).execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert token not in raw and len(raw) == 64


def test_password_change_revokes_sessions(store):
    store.create_user("analyst", "a-long-enough-password")
    token = store.login("analyst", "a-long-enough-password")
    store.set_password("analyst", "a-different-password-1")
    assert store.user_for_token(token) is None


def test_new_password_minimum_and_existing_accounts(store, monkeypatch):
    monkeypatch.setenv("ODI_MIN_PASSWORD_LENGTH", "4")
    store.create_user("existing", "1234")
    monkeypatch.delenv("ODI_MIN_PASSWORD_LENGTH")
    with pytest.raises(AuthError):
        store.create_user("other", "1234")
    assert store.login("existing", "1234")
