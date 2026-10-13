"""Error journal and its export without content (ADR 0016)."""
import json

from sqlite_repository import MARK

from odiapi import cli, journal
from odiapi.feedback import LOCAL_DIR
from odiapi.feedback.errors import export_errors


def raise_and_record(where, message, code=None):
    try:
        raise RuntimeError(code, message) if code is not None else RuntimeError(message)
    except RuntimeError as err:
        journal.record(where, err)


def test_record_keeps_the_full_text_locally():
    raise_and_record("cli feedback", f"Unknown column '{MARK}_COL' in 'field list'", 1054)
    entry = journal.read()[-1]
    assert entry["where"] == "cli feedback" and entry["class"] == "RuntimeError" and entry["code"] == 1054
    assert MARK in entry["message"]
    assert entry["frames"][-1][0].endswith("test_journal.py") and entry["frames"][-1][2] == "raise_and_record"


def test_export_replaces_content_by_tokens_and_keeps_the_shape(tmp_path):
    raise_and_record("probe p_sizes_design", f"Table '{MARK}_DB.SNP_TABLE' doesn't exist for user {MARK}_USER 12345678", 1146)
    target = export_errors(tmp_path / "out", "stage")
    text = target.read_text()
    assert MARK.lower() not in text.lower() and "12345678" not in text
    error = json.loads(text)["errors"][-1]
    assert error["where"] == "probe p_sizes_design" and error["error_class"] == "RuntimeError" and error["error_code"] == 1146
    assert "SNP_TABLE" in error["message"] and "table" in error["message"] and "exist" in error["message"]
    assert sum(1 for item in error["message"] if isinstance(item, str) and item.startswith("t_")) >= 3
    assert error["frames"][-1]["function"] == "raise_and_record" and error["frames"][-1]["line"] > 0
    tokens = json.loads((tmp_path / "out" / LOCAL_DIR / "odiapi-errors-tokens-stage.json").read_text())
    assert any(v["value"] == f"{MARK}_DB" for v in tokens.values())


def test_unexpected_cli_error_is_recorded_and_reported(monkeypatch, capsys):
    def boom(argv):
        raise ValueError(f"cannot handle {MARK}")

    monkeypatch.setattr(cli, "_main", boom)
    assert cli.main(["feedback"]) == 70
    assert journal.read()[-1]["where"] == "cli feedback"
    assert "recorded in" in capsys.readouterr().err


def test_recording_never_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("ODIAPI_JOURNAL", str(tmp_path))          # a directory: cannot be opened as a file
    raise_and_record("cli", "x")
    assert journal.read() == []
