"""Where settings and output live: the source checkout in development, ODIAPI_HOME in an installed release."""
from pathlib import Path

from odiapi import config


def test_root_is_the_checkout_in_development(monkeypatch):
    monkeypatch.delenv("ODIAPI_HOME", raising=False)
    assert config._root() == Path(__file__).resolve().parents[1]


def test_root_follows_odiapi_home(monkeypatch, tmp_path):
    monkeypatch.setenv("ODIAPI_HOME", str(tmp_path))
    assert config._root() == tmp_path
