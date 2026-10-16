"""Atlas dataflow overlay (ADR 0038): links between mappings only through datasets both ends resolve exactly."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_api_model import client, snap  # noqa: F401
from test_atlas import HIERARCHY

from odiapi.lineage import LineageService
from odiapi.lineage.tables import TableEdge, TableLineage, TableNode


def node(key, resolved=True):
    return TableNode(key=key, model_code='M', name=key.split('.')[-1], resolved=resolved, table_id=1 if resolved else None)


def edge(source, target, mapping, confidence):
    return TableEdge(source, target, mapping, f'M{mapping}', confidence)


TABLES = TableLineage(
    nodes={k: node(k) for k in ('M.S0', 'M.T1', 'M.T2', 'M.T3')} | {'?2.9.X': node('?2.9.X', False)},
    edges=[edge('M.S0', 'M.T1', 1, 'resolved'),            # mapping 1 writes T1
           edge('M.T1', 'M.T2', 2, 'resolved'),            # mapping 2 reads T1: a resolved link 1 -> 2
           edge('?2.9.X', 'M.T2', 2, 'name-only'),         # never a link
           edge('M.T2', 'M.T3', 3, 'opaque')])             # never a link


@pytest.fixture()
def dataflow(monkeypatch):
    original = LineageService.get

    def with_tables(self, sid):
        item = original(self, sid)
        return replace(item, source=replace(item.source, detail={**item.source.detail, **HIERARCHY}), tables=TABLES)
    monkeypatch.setattr(LineageService, 'get', with_tables)


def flows(client, s, visible):
    return client.get('/api/model/atlas/flows', params={'snapshot': s, 'visible': ','.join(visible)})


def test_a_link_exists_only_where_both_ends_resolve_the_same_dataset(client, dataflow):
    body = flows(client, snap(client), ['odi:mapping:1', 'odi:folder:11']).json()
    assert [(e['source'], e['target'], e['links'], e['datasets'], e['sample']) for e in body['edges']] == [
        ('odi:mapping:1', 'odi:folder:11', 1, 1, ['M.T1'])]
    assert body['stats'] == {'resolved_edges': 2, 'name_only_edges': 1, 'opaque_edges': 1,
                             'linked_mapping_pairs': 1, 'shared_datasets': 1}
    assert body['interpretation'] == 'resolved_dataset_links_not_execution'


def test_links_inside_one_visible_container_are_counted_not_drawn(client, dataflow):
    body = flows(client, snap(client), ['odi:project:1', 'odi:folder:10']).json()
    assert body['edges'] == [] and body['inside'] == 1 and body['outside'] == 0


def test_a_link_with_an_end_outside_the_visible_set_is_reported_not_guessed(client, dataflow):
    body = flows(client, snap(client), ['odi:mapping:1']).json()
    assert body['edges'] == [] and body['outside'] == 1


def test_flow_detail_lists_the_mappings_and_datasets_behind_an_edge(client, dataflow):
    s = snap(client)
    body = client.get('/api/model/atlas/flows/detail',
                      params={'snapshot': s, 'source': 'odi:mapping:1', 'target': 'odi:folder:11'}).json()
    assert body['total'] == 1 and body['truncated'] is False
    item = body['items'][0]
    assert (item['writer']['name'], item['reader']['name'], item['datasets']) == ('LOAD_FACT', 'OTHER_MAPPING', ['M.T1'])
    assert client.get('/api/model/atlas/flows/detail', params={'snapshot': s, 'source': 'x', 'target': 'odi:folder:11'}
                      ).status_code == 404


def test_flows_need_authentication_and_a_current_snapshot(client, dataflow):
    s = snap(client)
    assert TestClient(client.app).get('/api/model/atlas/flows', params={'snapshot': s}).status_code == 401
    assert flows(client, 'gone', []).status_code == 409
    assert flows(client, s, ['not-a-node', 'odi:folder:10']).json()['edges'] == []      # unknown ids are ignored
