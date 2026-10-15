"""Tour account state is closed-vocabulary app data, never ODI content or review notes."""
import sqlite3

import pytest
from fastapi.testclient import TestClient
from test_api import FakeReader, PASSWORD

from odiapi.api import create_app
from odiapi.auth import AuthStore
from odiapi.lineage import LineageService


@pytest.fixture()
def progress_client():
    store = AuthStore(':memory:')
    for name in ('first', 'second'):
        store.create_user(name, PASSWORD)
    reader = FakeReader()
    with TestClient(create_app(reader=reader, store=store, lineage=LineageService(reader))) as client:
        yield client


def test_progress_requires_auth_and_is_per_account(progress_client):
    c = progress_client
    body = {'version': 'product-tour:v1', 'index': 7, 'language': 'en', 'finished': False}
    assert c.get('/api/preferences/tour').status_code == 401
    assert c.put('/api/preferences/tour', json=body).status_code == 401
    c.post('/api/login', json={'username': 'first', 'password': PASSWORD})
    assert c.put('/api/preferences/tour', json=body).json() == body
    assert c.get('/api/preferences/tour').headers['cache-control'] == 'no-store'
    c.post('/api/logout')
    c.post('/api/login', json={'username': 'second', 'password': PASSWORD})
    assert c.get('/api/preferences/tour').json()['index'] == 0
    c.post('/api/logout')
    c.post('/api/login', json={'username': 'first', 'password': PASSWORD})
    assert c.get('/api/preferences/tour').json() == body


@pytest.mark.parametrize('change', [{'index': -1}, {'index': 16}, {'index': True}, {'index': '1'},
                                   {'language': 'xx'}, {'version': 'future'}, {'notes': 'must-not-store'},
                                   {'source_id': 'private'}, {'finished': 'yes'}])
def test_progress_rejects_source_content_and_invalid_values(progress_client, change):
    c = progress_client
    c.post('/api/login', json={'username': 'first', 'password': PASSWORD})
    body = {'version': 'product-tour:v1', 'index': 0, 'language': 'fa', 'finished': False, **change}
    assert c.put('/api/preferences/tour', json=body).status_code == 422
    assert c.get('/api/preferences/tour').json()['index'] == 0


def test_progress_migrates_old_app_database_without_touching_existing_users(tmp_path):
    path = tmp_path/'old.db'
    db = sqlite3.connect(path)
    db.executescript('CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,'
                    'password_hash TEXT NOT NULL, created_at REAL NOT NULL,disabled INTEGER NOT NULL DEFAULT 0);')
    db.close()
    store = AuthStore(path)
    store.create_user('first', PASSWORD)
    store.save_tour_progress('first', 'product-tour:v1', 15, 'fa', True)
    store.close()
    reopened = AuthStore(path)
    assert reopened.list_users() == ['first']
    assert reopened.tour_progress('first')['finished'] and reopened.tour_progress('first')['index'] == 15
    reopened.close()
