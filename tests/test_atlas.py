"""Atlas (ADR 0036): progressive structure overview over retained snapshots; inventory, never a score."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_api_model import client, snap  # noqa: F401

from odiapi.lineage import LineageService

HIERARCHY = {
    'wf_projects': ({'id': 1, 'name': 'COMMERCE'},),
    'wf_folders': ({'id': 10, 'name': 'Transform', 'project_id': 1, 'parent_id': None},
                   {'id': 11, 'name': 'Analytics', 'project_id': 1, 'parent_id': 10}),
    'wf_mappings': ({'id': 1, 'name': 'LOAD_FACT', 'folder_id': 10, 'project_id': 1},
                    {'id': 2, 'name': 'OTHER_MAPPING', 'folder_id': 11, 'project_id': 1},
                    {'id': 3, 'name': 'EMPTY_ONE', 'folder_id': 10, 'project_id': 1},
                    {'id': 4, 'name': 'ORPHAN', 'folder_id': 999, 'project_id': 1}),
    'wf_packages': ({'id': 5, 'name': 'PK', 'folder_id': 10},),
}


@pytest.fixture()
def hierarchy(monkeypatch):
    original = LineageService.get

    def with_hierarchy(self, sid):
        item = original(self, sid)
        return replace(item, source=replace(item.source, detail={**item.source.detail, **HIERARCHY}))
    monkeypatch.setattr(LineageService, 'get', with_hierarchy)


def atlas(client, s, **params):
    return client.get('/api/model/atlas', params={'snapshot': s, **params})


def test_root_shows_collapsed_containers_and_never_hides_orphans(client, hierarchy):
    s = snap(client)
    body = atlas(client, s).json()
    kinds = {(i['kind'], i['name']): i for i in body['items']}
    assert set(kinds) == {('project', 'COMMERCE'), ('mapping', 'ORPHAN')}
    assert kinds[('mapping', 'ORPHAN')]['relation_state'] == 'missing_parent'
    assert body['path'] == [] and body['parent'] is None and body['lens'] == 'structure'


def test_container_summaries_are_inventories_of_descendants(client, hierarchy):
    s = snap(client)
    project = atlas(client, s).json()['items'][0]
    assert project['counts']['mappings'] == 3 and project['counts']['with_content'] == 2
    assert project['counts']['artifacts'] == 1 and project['counts']['operations'] == 5
    assert project['statuses'].get('no_content') == 1                 # a mapping without components is not "complete"
    assert 'score' not in str(project).lower()
    folder = atlas(client, s, parent=project['id']).json()['items']
    assert [(i['kind'], i['name']) for i in folder] == [('folder', 'Transform')]
    assert folder[0]['expandable'] and folder[0]['counts']['mappings'] == 3


def test_folder_children_mix_folders_and_mappings_in_a_stable_order(client, hierarchy):
    s = snap(client)
    kids = atlas(client, s, parent='odi:folder:10').json()
    assert [(i['kind'], i['name']) for i in kids['items']] == [
        ('folder', 'Analytics'), ('mapping', 'EMPTY_ONE'), ('mapping', 'LOAD_FACT')]
    assert [p['name'] for p in kids['path']] == ['COMMERCE', 'Transform']
    empty = next(i for i in kids['items'] if i['name'] == 'EMPTY_ONE')
    assert empty['status'] == 'no_content' and empty['expandable'] is False


def test_a_mapping_opens_into_its_operations_with_their_connections(client, hierarchy):
    s = snap(client)
    body = atlas(client, s, parent='odi:mapping:1').json()
    assert [i['id'] for i in body['items']] == ['odi:operation:1', 'odi:operation:2', 'odi:operation:3']
    assert {(e['source'], e['target']) for e in body['edges']} == {('odi:operation:1', 'odi:operation:2'),
                                                                 ('odi:operation:2', 'odi:operation:3')}
    assert all(i['kind'] == 'operation' and i['expandable'] is False and i['mapping_id'] == 1 for i in body['items'])
    nothing = atlas(client, s, parent='odi:mapping:3').json()
    assert nothing['items'] == [] and 'no components' in nothing['note']


def test_search_returns_the_path_to_reveal(client, hierarchy):
    s = snap(client)
    hits = client.get('/api/model/atlas/search', params={'snapshot': s, 'q': 'load'}).json()['items']
    assert [(h['kind'], h['name']) for h in hits] == [('mapping', 'LOAD_FACT')]
    assert hits[0]['path'] == ['odi:project:1', 'odi:folder:10']
    assert client.get('/api/model/atlas/search', params={'snapshot': s, 'q': 'x'}).status_code == 422


def test_paging_is_snapshot_and_container_bound(client, hierarchy):
    s = snap(client)
    first = atlas(client, s, limit=1).json()
    assert len(first['items']) == 1 and first['next_cursor']
    second = atlas(client, s, limit=1, cursor=first['next_cursor']).json()
    assert second['items'][0]['id'] != first['items'][0]['id'] and second['next_cursor'] is None
    assert atlas(client, s, parent='odi:folder:10', limit=1, cursor=first['next_cursor']).status_code == 409


def test_errors_are_safe_and_auth_is_required(client, hierarchy):
    s = snap(client)
    assert atlas(client, s, parent='odi:folder:999').status_code == 404
    assert atlas(client, s, parent='odi:operation:1').status_code == 404       # operations are leaves
    assert atlas(client, s, lens='dataflow').status_code == 422                # only the structure lens exists yet
    assert atlas(client, 'gone').status_code == 409
    assert TestClient(client.app).get('/api/model/atlas', params={'snapshot': s}).status_code == 401
    assert TestClient(client.app).get('/api/model/atlas/search', params={'snapshot': s, 'q': 'ab'}).status_code == 401


def test_cyclic_containers_surface_at_the_root_with_their_reason(client, monkeypatch):
    original = LineageService.get

    def cyclic(self, sid):
        item = original(self, sid)
        detail = {**item.source.detail, 'wf_projects': (), 'wf_packages': (),
                  'wf_folders': ({'id': 20, 'name': 'LOOP', 'parent_id': 20},),
                  'wf_mappings': ({'id': 1, 'name': 'LOAD_FACT', 'folder_id': 20, 'project_id': None},)}
        return replace(item, source=replace(item.source, detail=detail))
    monkeypatch.setattr(LineageService, 'get', cyclic)
    items = atlas(client, snap(client)).json()['items']
    assert {(i['name'], i['relation_state']) for i in items} == {('LOOP', 'cyclic_parent_chain'),
                                                               ('LOAD_FACT', 'cyclic_parent_chain')}


def test_summaries_roll_up_through_deep_trees_quickly():
    import time
    from odiapi.api import atlas as atlas_mod
    from odiapi.api.browse import hierarchy_items
    from types import SimpleNamespace
    folders = tuple({'id': 100 + i, 'name': f'F{i}', 'project_id': 1, 'parent_id': (100 + i - 50) if i >= 50 else None}
                    for i in range(100))
    mappings = tuple({'id': m, 'name': f'M{m}', 'folder_id': 100 + m % 100, 'project_id': 1} for m in range(1, 2001))
    source = SimpleNamespace(detail={'wf_projects': ({'id': 1, 'name': 'P'},), 'wf_folders': folders, 'wf_mappings': mappings})
    stats = {m: {'operations': 4, 'status': 'partial' if m % 7 == 0 else 'known', 'review': 1} for m in range(1, 1801)}
    started = time.perf_counter()
    index = atlas_mod.build_index(hierarchy_items(source), stats)
    elapsed = time.perf_counter() - started
    top = atlas_mod.item(index, 'odi:project:1')
    assert top['counts']['mappings'] == 2000 and top['counts']['with_content'] == 1800 and top['counts']['operations'] == 7200
    assert top['statuses']['no_content'] == 200 and top['status'] == 'partial'
    assert elapsed < 3, f'indexing 2000 mappings took {elapsed:.1f}s'

