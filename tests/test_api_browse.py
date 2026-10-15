"""All fixtures invented. New views must use retained snapshots and distinguish missing from empty."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_api_model import client, snap  # noqa: F401

from odiapi.contracts import LIMITS, validate_document, to_dict
from odiapi.lineage import LineageService
from odiapi.workflow import build_workflow


@pytest.mark.parametrize('path', ['objects?kind=project', 'lineage/tables?', 'lineage/graph?key=ODS.SRC',
                                  'lineage/columns?table=ODS.SRC', 'lineage/column-graph?key=ODS.SRC.ID',
                                  'hierarchy?', 'quality?', 'load-plan?plan=1'])
def test_browsing_requires_auth_and_a_retained_snapshot(client, path):
    route = '/api/model/'+path+'&snapshot=gone'
    assert TestClient(client.app).get(route).status_code == 401
    assert client.get(route).status_code == 409


def test_paged_metadata_and_source_states(client):
    s = snap(client)
    packages = client.get('/api/model/objects', params={'snapshot': s, 'kind': 'package'}).json()
    assert packages['availability'] == 'available' and packages['items'][0]['name'] == 'PK_LOAD'
    assert packages['body_availability'] == 'not_applicable'
    procedures = client.get('/api/model/objects', params={'snapshot': s, 'kind': 'procedure'}).json()
    assert procedures['body_availability'] == 'available'         # collected; the fake holds no procedures
    assert client.get('/api/model/objects', params={'snapshot': s, 'kind': 'not_a_dataset'}).status_code == 422
    assert client.get('/api/model/objects', params={'snapshot': s, 'kind': 'package', 'q': 'missing'}).json()['items'] == []


def test_cursor_binds_to_object_kind_and_search(client):
    s = snap(client)
    a = client.get('/api/model/lineage/tables', params={'snapshot': s, 'limit': 1}).json()
    assert a['next_cursor'] and a['total'] == 2
    b = client.get('/api/model/lineage/tables', params={'snapshot': s, 'limit': 1, 'cursor': a['next_cursor']}).json()
    assert b['items'][0]['key'] != a['items'][0]['key'] and b['next_cursor'] is None
    assert client.get('/api/model/objects', params={'snapshot': s, 'kind': 'package', 'cursor': a['next_cursor']}).status_code == 409
    assert client.get('/api/model/lineage/tables', params={'snapshot': s, 'q': 'different', 'cursor': a['next_cursor']}).status_code == 409


def test_lineage_graph_is_renderer_neutral_and_root_preserving(client, monkeypatch):
    s = snap(client)
    body = client.get('/api/model/lineage/graph', params={'snapshot': s, 'key': 'ODS.SRC'}).json()
    validate_document({'contract': 'graph', 'version': '1.2.0', 'body': body['graph']})
    assert body['graph']['root'] == 'ODS.SRC' and len(body['graph']['edges']) == 1
    assert body['interpretation'] == 'possible_dependency_not_execution'
    import odiapi.api.browse as browse
    monkeypatch.setattr(browse, 'LIMITS', replace(LIMITS, max_graph_nodes=1))
    limited = client.get('/api/model/lineage/graph', params={'snapshot': s, 'key': 'ODS.SRC'}).json()['graph']
    assert limited['truncated'] and limited['nodes'][0]['id'] == 'ODS.SRC'
    assert limited['hidden_nodes'] == 1 and limited['hidden_edges'] == 1 and limited['edges'] == []


def test_column_graph_validates_identity_and_retains_rule_evidence(client):
    s = snap(client)
    columns = client.get('/api/model/lineage/columns', params={'snapshot': s, 'table': 'DW.FACT'}).json()
    assert columns['total'] == 2 and columns['snapshot_id'] == s
    graph = client.get('/api/model/lineage/column-graph', params={'snapshot': s, 'key': 'DW.FACT.AMOUNT'}).json()
    assert graph['graph']['edges'] and graph['flows'][0]['rules']
    isolated = client.get('/api/model/lineage/column-graph', params={'snapshot': s, 'key': 'DW.FACT.NOTE'}).json()
    assert len(isolated['graph']['nodes']) == 1 and isolated['graph']['edges'] == []
    bad = client.get('/api/model/lineage/column-graph', params={'snapshot': s, 'key': '<script>private</script>'})
    assert bad.status_code == 404 and 'private' not in bad.text


def test_retained_lineage_is_readable_after_refresh(client):
    s = snap(client)
    before = client.get('/api/model/lineage/graph', params={'snapshot': s, 'key': 'ODS.SRC'}).json()
    client.post('/api/lineage/refresh')
    after = client.get('/api/model/lineage/graph', params={'snapshot': s, 'key': 'ODS.SRC'}).json()
    assert before == after and after['snapshot_id'] == s


def test_missing_dataset_is_not_empty_inventory(client, monkeypatch):
    s = snap(client)
    original = LineageService.get
    def with_missing(self, sid):
        item = original(self, sid)
        return replace(item, source=replace(item.source, missing={**item.source.missing, 'wf_projects': ('column_missing',)}))
    monkeypatch.setattr(LineageService, 'get', with_missing)
    body = client.get('/api/model/objects', params={'snapshot': s, 'kind': 'project'}).json()
    assert body['availability'] == 'unavailable' and body['reasons'] == ['column_missing']
    inv = client.get('/api/model/inventory', params={'snapshot': s}).json()
    assert inv['kinds']['project']['unavailable'] == 1


def test_workflow_rejects_cross_package_successor(client, monkeypatch):
    original = LineageService.get
    def two_packages(self, sid):
        item = original(self, sid)
        detail = dict(item.source.detail)
        detail['wf_steps'] = tuple({**s, 'package_id': 2} if s['id'] == 2 else s for s in detail['wf_steps'])
        return replace(item, source=replace(item.source, detail=detail))
    monkeypatch.setattr(LineageService, 'get', two_packages)
    s = snap(client)
    body = client.get('/api/model/workflow', params={'snapshot': s, 'package': 1}).json()
    assert body['steps'][0]['on_success'] is None
    assert 'unbound_reference' in body['steps'][0]['quality']['reasons']


def test_hierarchy_reports_cycles_orphans_without_invented_parentage():
    from types import SimpleNamespace
    from odiapi.api.browse import hierarchy_items
    source = SimpleNamespace(detail={
        'wf_projects': ({'id': 1, 'name': 'PROJECT'},),
        'wf_folders': ({'id': 2, 'name': 'NORMAL', 'project_id': 1, 'parent_id': None},
                       {'id': 3, 'name': 'CYCLE', 'parent_id': 3},
                       {'id': 4, 'name': 'ORPHAN', 'parent_id': 999}),
        'wf_packages': ({'id': 5, 'name': 'PACKAGE', 'folder_id': 2},),
    })
    nodes = hierarchy_items(source)
    assert nodes['odi:folder:2']['browse_parent'] == 'odi:project:1'
    assert nodes['odi:package:5']['browse_parent'] == 'odi:folder:2'
    assert nodes['odi:folder:3']['relation_state'] == 'cyclic_parent_chain'
    assert nodes['odi:folder:4']['relation_state'] == 'missing_parent'
    assert nodes['odi:folder:3']['browse_parent'] is None
    assert nodes['odi:folder:4']['source_parent'] == 'odi:folder:999'


def test_quality_counts_only_operations_and_missing_dimensions_are_unknown(client):
    body = client.get('/api/model/quality', params={'snapshot': snap(client), 'limit': 1}).json()
    assert body['scope'] == 'represented_operations_only' and body['total'] == 5
    assert body['next_cursor'] and len(body['items']) == 1
    lineage = body['summary']['lineage_coverage']
    assert sum(lineage.values()) == 5 and lineage.get('known', 0) >= 1      # covered by a rule of the derivation
    assert 'complete' not in lineage and body['summary']['semantic_coverage']


def test_hierarchy_unknown_container_is_safe(client):
    s = snap(client)
    body = client.get('/api/model/hierarchy', params={'snapshot': s}).json()
    assert body['items'][0]['name'] == 'PK_LOAD'
    bad = client.get('/api/model/hierarchy', params={'snapshot': s, 'parent': 'private-canary'})
    assert bad.status_code == 404 and 'canary' not in bad.text


def test_multiple_invocation_keys_are_preserved_not_guessed():
    from types import SimpleNamespace
    source = SimpleNamespace(components=({'mapping_id': 1},), missing={}, detail={
        'wf_procedures': ({'id': 2},), 'wf_steps': ({'id': 1, 'package_id': 1, 'mapping_id': 1,
            'procedure_id': 2, 'raw_type': 'unknown', 'position': 1},)})
    step = build_workflow(source).steps['odi:step:1']
    assert step.invokes is None and 'multiple_invocation_references' in step.unsupported
    assert dict(step.parameters) == {'mapping_id': '1', 'procedure_id': '2'}
    assert dict(to_dict(step.quality)['states'])['semantic_coverage'] == 'partial'


def test_long_unicode_mapping_search_can_follow_its_own_cursor(client, monkeypatch):
    from test_api_model import DetailReader
    text = 'آ'*200
    monkeypatch.setattr(DetailReader, 'COMPS', [{**row, 'mapping_name': text+str(row['mapping_id'])}
                                             for row in DetailReader.COMPS])
    s = snap(client)
    first = client.get('/api/model/mappings', params={'snapshot': s, 'q': text, 'limit': 1}).json()
    assert first['total'] == 2 and len(first['next_cursor']) < 400
    assert client.get('/api/model/mappings', params={'snapshot': s, 'q': text, 'limit': 1,
                                                   'cursor': first['next_cursor']}).status_code == 200


def test_load_plan_retains_nested_containment_and_unresolved_scenario(client, monkeypatch):
    original = LineageService.get
    def with_plan(self, sid):
        item = original(self, sid)
        detail = {**item.source.detail, 'wf_load_plans': ({'id': 1, 'name': 'SYNTHETIC_PLAN'},),
                  'wf_load_plan_steps': ({'id': 1, 'name': 'GROUP', 'load_plan_id': 1, 'parent_id': None},
                    {'id': 2, 'name': 'SCENARIO', 'load_plan_id': 1, 'parent_id': 1,
                     'scenario_name': 'MISSING', 'scenario_version': '002'},
                    {'id': 3, 'name': 'ORPHAN', 'load_plan_id': 1, 'parent_id': 999})}
        return replace(item, source=replace(item.source, detail=detail))
    monkeypatch.setattr(LineageService, 'get', with_plan)
    body = client.get('/api/model/load-plan', params={'snapshot': snap(client), 'plan': 1}).json()
    assert len(body['graph']['nodes']) == 4 and len(body['graph']['edges']) == 2
    assert all(e['kind'] == 'contains' for e in body['graph']['edges'])
    assert body['steps'][1]['scenario_resolved'] is False
    assert {'id': 3, 'reason': 'missing_parent'} in body['issues']
    assert body['interpretation'] == 'stored_containment_not_execution_order'


def test_mappings_are_placed_under_their_stored_folder_and_orphans_are_reported():
    from types import SimpleNamespace
    from odiapi.api.browse import hierarchy_items
    source = SimpleNamespace(detail={
        'wf_projects': ({'id': 1, 'name': 'PROJECT'},),
        'wf_folders': ({'id': 2, 'name': 'F', 'project_id': 1, 'parent_id': None},),
        'wf_mappings': ({'id': 10, 'name': 'M1', 'folder_id': 2, 'project_id': 1},
                        {'id': 11, 'name': 'M2', 'folder_id': None, 'project_id': 1},
                        {'id': 12, 'name': 'M3', 'folder_id': 77, 'project_id': 1}),
    })
    nodes = hierarchy_items(source)
    assert nodes['odi:mapping:10']['browse_parent'] == 'odi:folder:2'
    assert nodes['odi:mapping:11']['browse_parent'] == 'odi:project:1'     # no folder stored: its project, not a guess
    assert nodes['odi:mapping:12']['relation_state'] == 'missing_parent' and nodes['odi:mapping:12']['browse_parent'] is None


def test_hierarchy_limits_no_longer_claim_mapping_folders_are_uncollected(client):
    s = snap(client)
    body = client.get('/api/model/hierarchy', params={'snapshot': s}).json()
    assert 'mapping_folder_not_collected' not in body['limits']


def test_inventory_counts_stored_mappings_and_those_without_components():
    from types import SimpleNamespace
    wf = build_workflow(SimpleNamespace(components=({'mapping_id': 10},), detail={
        'wf_mappings': [{'id': 10, 'name': 'A'}, {'id': 11, 'name': 'B'}]}))
    assert wf.inventory['mapping'] == {'represented': 2, 'interpreted': 1, 'opaque': 1, 'unavailable': 0}


def test_native_components_carry_their_stored_ports_in_stored_order(client, monkeypatch):
    s = snap(client)
    original = LineageService.get

    def with_ports(self, sid):
        item = original(self, sid)
        rows = ({'id': 5, 'comp_id': 1, 'name': 'OUTPUT1', 'direction': 'O', 'cp_order': 0, 'cp_pos': 0},
                {'id': 4, 'comp_id': 1, 'name': 'INPUT1', 'direction': 'I', 'cp_order': 1, 'cp_pos': 0})
        return replace(item, source=replace(item.source, detail={**item.source.detail, 'connection_points': rows}))
    monkeypatch.setattr(LineageService, 'get', with_ports)
    body = client.get('/api/model/mapping-source', params={'snapshot': s, 'mapping': 1}).json()
    node = next(n for n in body['graph']['nodes'] if n['id'] == 'odi:component:1')
    assert [(p['name'], p['direction']) for p in node['ports']] == [('OUTPUT1', 'out'), ('INPUT1', 'in')]


def test_overview_names_where_to_start_and_where_to_look_without_scores(client):
    s = snap(client)
    o = client.get('/api/model/overview', params={'snapshot': s}).json()
    assert o['totals']['mappings'] == 2 and o['start']
    assert set(o['start'][0]) == {'id', 'name', 'operations', 'status'}
    assert all({'reason', 'text', 'count'} <= set(r) for r in o['review'])
    assert 'score' not in str(o).lower() and o['scope'] == 'represented_objects_only'
    assert client.get('/api/model/overview', params={'snapshot': 'gone'}).status_code == 409


def test_operation_detail_names_its_inputs_and_outputs(client):
    s = snap(client)
    d = client.get('/api/model/operations', params={'snapshot': s, 'id': 'odi:operation:3'}).json()
    assert d['labels'] and all(isinstance(v, str) for v in d['labels'].values())
    assert set(d['labels']) == set(d['operation']['inputs']) | set(d['operation']['outputs'])



def _with_fields(monkeypatch, attribute_types=True):
    original = LineageService.get

    def patched(self, sid):
        item = original(self, sid)
        cps = ({'id': 5, 'comp_id': 1, 'name': 'OUTPUT1', 'direction': 'O', 'cp_order': 0, 'cp_pos': 0},
               {'id': 4, 'comp_id': 1, 'name': 'INPUT1', 'direction': 'I', 'cp_order': 1, 'cp_pos': 0})
        types = ({'id': 41, 'cp_id': 5, 'name': 'AMOUNT', 'internal_type': 'NUMERIC', 'external_type': None,
                  'position': '2'},
                 {'id': 40, 'cp_id': 5, 'name': 'ID', 'internal_type': None, 'external_type': 'VARCHAR2',
                  'position': '1'},
                 {'id': 42, 'cp_id': 999, 'name': 'ORPHAN', 'internal_type': None, 'external_type': None,
                  'position': '1'})
        detail = {**item.source.detail, 'connection_points': cps}
        if attribute_types:
            detail['attribute_types'] = types
        else:
            detail.pop('attribute_types', None)
        return replace(item, source=replace(item.source, detail=detail))
    monkeypatch.setattr(LineageService, 'get', patched)


def test_native_components_list_their_stored_fields_in_stored_order(client, monkeypatch):
    s = snap(client)
    _with_fields(monkeypatch)
    body = client.get('/api/model/mapping-source', params={'snapshot': s, 'mapping': 1}).json()
    assert body['fields_availability'] == 'available'
    fields = body['fields']['odi:component:1']
    assert [(f['name'], f['type'], f['port'], f['direction']) for f in fields] == [
        ('ID', 'VARCHAR2', 'OUTPUT1', 'out'), ('AMOUNT', 'NUMERIC', 'OUTPUT1', 'out')]
    assert 'odi:component:2' not in body['fields']                     # no rows: nothing is claimed
    assert 'ORPHAN' not in str(body['fields'])                          # attribute of an unknown port is not placed
    assert body['fields_truncated'] == {}


def test_native_field_inventory_says_when_it_was_not_collected(client, monkeypatch):
    s = snap(client)
    _with_fields(monkeypatch, attribute_types=False)
    body = client.get('/api/model/mapping-source', params={'snapshot': s, 'mapping': 1}).json()
    assert body['fields_availability'] == 'not_collected' and body['fields'] == {}


def test_quality_by_mapping_counts_each_dimension_separately_without_a_score(client):
    s = snap(client)
    body = client.get('/api/model/quality/mappings', params={'snapshot': s}).json()
    assert body['total'] == 2 and body['scope'] == 'represented_operations_only'
    row = next(r for r in body['items'] if r['id'] == 1)
    assert row['name'] == 'LOAD_FACT' and row['operations'] == 3
    assert set(row['states']) == {'capture', 'parsing', 'binding', 'type_dialect', 'semantic_coverage',
                                  'lineage_coverage'}
    for dim, counts in row['states'].items():
        assert sum(counts.values()) == 3, dim                  # every operation counted once per dimension
    assert 'score' not in str(body).lower()
    assert client.get('/api/model/quality/mappings', params={'snapshot': 'gone'}).status_code == 409


def test_quality_page_can_be_limited_to_one_mapping(client):
    s = snap(client)
    one = client.get('/api/model/quality', params={'snapshot': s, 'mapping': 2}).json()
    assert one['total'] == 2 and {r['mapping_id'] for r in one['items']} == {2}
    assert sum(one['summary']['capture'].values()) == 2
    assert client.get('/api/model/quality', params={'snapshot': s, 'mapping': 99}).status_code == 404
