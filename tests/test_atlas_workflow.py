"""Atlas workflow lens (ADR 0037): packages, steps and load plans as stored containment; never execution order."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_api_model import client, snap  # noqa: F401
from test_atlas import HIERARCHY

from odiapi.lineage import LineageService


def step(sid, pkg, pos, raw="F", mapping=None, proc=None, ok=None, ko=None):
    return {"id": sid, "package_id": pkg, "name": f"S{sid}", "position": pos, "raw_type": raw,
            "mapping_id": mapping, "procedure_id": proc, "variable_id": None, "interface_id": None, "model_id": None,
            "ok_next_step": ok, "ko_next_step": ko, "ok_exit": None, "ko_exit": None, "retry_count": None,
            "retry_interval": None, "variable_operation": None, "context_code": None}


WORKFLOW = {
    'wf_packages': ({'id': 5, 'name': 'PK', 'folder_id': 10}, {'id': 6, 'name': 'EMPTY_PK', 'folder_id': 11}),
    'wf_steps': (step(1, 5, 1, mapping=1, ok=2, ko=3), step(2, 5, 2, proc=20), step(3, 5, 3)),
    'wf_procedures': ({'id': 20, 'name': 'CLEANUP'},),
    'wf_load_plans': ({'id': 7, 'name': 'NIGHTLY'}, {'id': 8, 'name': 'EMPTY_PLAN'}),
    'wf_scenarios': ({'id': 1, 'name': 'SC', 'version': '001'},),
    'wf_load_plan_steps': (
        {'id': 70, 'load_plan_id': 7, 'parent_id': None, 'name': 'Root', 'raw_type': 'SERIAL', 'position': 1,
         'enabled': 1, 'scenario_name': None, 'scenario_version': None},
        {'id': 71, 'load_plan_id': 7, 'parent_id': 70, 'name': 'Run SC', 'raw_type': 'RUN_SCENARIO', 'position': 1,
         'enabled': 1, 'scenario_name': 'SC', 'scenario_version': '001'},
        {'id': 72, 'load_plan_id': 7, 'parent_id': 70, 'name': 'Run GONE', 'raw_type': 'RUN_SCENARIO', 'position': 2,
         'enabled': 1, 'scenario_name': 'GONE', 'scenario_version': '001'},
        {'id': 73, 'load_plan_id': 7, 'parent_id': 999, 'name': 'Stray', 'raw_type': 'SERIAL', 'position': 3,
         'enabled': 1, 'scenario_name': None, 'scenario_version': None}),
}


@pytest.fixture()
def workflow(monkeypatch):
    original = LineageService.get

    def with_workflow(self, sid):
        item = original(self, sid)
        return replace(item, source=replace(item.source, detail={**item.source.detail, **HIERARCHY, **WORKFLOW}))
    monkeypatch.setattr(LineageService, 'get', with_workflow)


def wf(client, s, **params):
    return client.get('/api/model/atlas', params={'snapshot': s, 'lens': 'workflow', **params})


def test_root_has_projects_and_one_load_plans_container(client, workflow):
    items = {(i['kind'], i['name']): i for i in wf(client, snap(client)).json()['items']}
    assert set(items) == {('project', 'COMMERCE'), ('load_plans', 'Load plans')}
    project = items[('project', 'COMMERCE')]
    assert project['counts'] == {'packages': 2, 'steps': 3} and project['statuses'].get('no_content') == 1
    assert items[('load_plans', 'Load plans')]['counts'] == {'load_plans': 2, 'steps': 4}


def test_folders_show_packages_not_mappings(client, workflow):
    s = snap(client)
    kids = wf(client, s, parent='odi:folder:10').json()
    assert [(i['kind'], i['name']) for i in kids['items']] == [('folder', 'Analytics'), ('package', 'PK')]
    pk = kids['items'][1]
    assert pk['expandable'] and pk['counts']['steps'] == 3 and pk['status'] == 'partial'
    empty = wf(client, s, parent='odi:folder:11').json()['items'][0]
    assert empty['name'] == 'EMPTY_PK' and empty['status'] == 'no_content' and empty['expandable'] is False


def test_a_package_opens_into_steps_in_stored_order_with_what_they_invoke(client, workflow):
    body = wf(client, snap(client), parent='odi:package:5').json()
    assert [i['id'] for i in body['items']] == ['odi:step:1', 'odi:step:2', 'odi:step:3']
    first = body['items'][0]
    assert first['invokes'] == 'odi:mapping:1' and first['invokes_name'] == 'LOAD_FACT' and first['raw_type'] == 'F'
    assert body['items'][1]['invokes_name'] == 'CLEANUP'
    assert {(e['source'], e['target'], e['label']) for e in body['edges']} == {
        ('odi:step:1', 'odi:step:2', 'ok'), ('odi:step:1', 'odi:step:3', 'ko')}
    assert 'order' not in str(body.get('interpretation', ''))
    nothing = wf(client, snap(client), parent='odi:package:6').json()
    assert nothing['items'] == [] and 'no steps' in nothing['note']


def test_load_plans_open_into_stored_containment_and_flag_unresolved_scenarios(client, workflow):
    s = snap(client)
    plans = wf(client, s, parent='odi:load_plans').json()['items']
    assert [(p['name'], p['expandable']) for p in plans] == [('EMPTY_PLAN', False), ('NIGHTLY', True)]
    top = wf(client, s, parent='odi:load_plan:7').json()
    assert [(i['name'], i['relation_state']) for i in top['items']] == [('Root', 'stored_parent_keys'),
                                                                        ('Stray', 'missing_parent')]
    kids = wf(client, s, parent='odi:load_plan_step:70').json()
    assert [(i['name'], i['status']) for i in kids['items']] == [('Run SC', 'known'), ('Run GONE', 'partial')]
    assert [p['name'] for p in kids['path']] == ['Load plans', 'NIGHTLY', 'Root']


def test_search_and_errors_in_the_workflow_lens(client, workflow):
    s = snap(client)
    hits = client.get('/api/model/atlas/search', params={'snapshot': s, 'q': 'night', 'lens': 'workflow'}).json()['items']
    assert [(h['kind'], h['path']) for h in hits] == [('load_plan', ['odi:load_plans'])]
    pk = client.get('/api/model/atlas/search', params={'snapshot': s, 'q': 'pk', 'lens': 'workflow'}).json()['items']
    assert {h['name'] for h in pk} == {'PK', 'EMPTY_PK'} and pk[0]['path'][0] == 'odi:project:1'
    assert wf(client, s, parent='odi:mapping:1').status_code == 404            # mappings are not part of this lens
    assert wf(client, s, parent='odi:load_plan:99').status_code == 404
    assert wf(client, s, parent='odi:load_plan_step:99').status_code == 404
    assert wf(client, 'gone').status_code == 409
    assert TestClient(client.app).get('/api/model/atlas', params={'snapshot': s, 'lens': 'workflow'}).status_code == 401
