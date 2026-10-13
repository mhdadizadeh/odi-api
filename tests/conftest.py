import pytest


@pytest.fixture(autouse=True)
def journal_in_tmp(tmp_path_factory, monkeypatch):
    """Tests must not write into the error journal of the development installation."""
    monkeypatch.setenv("ODIAPI_JOURNAL", str(tmp_path_factory.mktemp("journal") / "errors.jsonl"))
