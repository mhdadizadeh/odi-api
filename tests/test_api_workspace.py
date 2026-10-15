"""UX5 mapping slice: native-source evidence links, source auth, bounded graphs and scoped CSP."""
from dataclasses import replace

from fastapi.testclient import TestClient

from test_api_model import client, snap  # noqa: F401 - shared invented-data fixture
from odiapi.contracts import Evidence, EvidenceRef, LIMITS, validate_document


def test_source_requires_auth_and_snapshot(client):
    anonymous = TestClient(client.app)
    assert anonymous.get('/api/model/mapping-source?snapshot=x&mapping=1').status_code == 401
    assert client.get('/api/model/mapping-source?snapshot=gone&mapping=1').status_code == 409
    assert client.get('/api/model/mapping-source', params={'snapshot': snap(client), 'mapping': 999}).status_code == 404


def test_native_graph_retains_source_types_and_explicit_links(client):
    s = snap(client)
    body = client.get('/api/model/mapping-source', params={'snapshot': s, 'mapping': 1}).json()
    validate_document({'contract': 'graph', 'version': '1.2.0', 'body': body['graph']})
    assert [n['label'] for n in body['graph']['nodes']] == ['SRC', 'FLT', 'FACT']
    assert [c['type'] for c in body['components']] == ['DATASTORE', 'FILTER', 'DATASTORE']
    assert len(body['graph']['edges']) == 2
    assert body['origin_links'] == [
        {'source_id': f'odi:component:{i}', 'operation_id': f'odi:operation:{i}'} for i in (1, 2, 3)]


def test_source_text_is_delivered_as_data_not_markup(client):
    body = client.get('/api/model/mapping-source', params={'snapshot': snap(client), 'mapping': 2}).json()
    assert any(n['label'] == '<script>x</script>' for n in body['graph']['nodes'])


def test_origin_links_are_many_to_many_evidence_not_id_arithmetic(client, monkeypatch):
    from odiapi.semantics.model import SemanticModel
    original = SemanticModel.operations_of

    def multi_origins(self, mapping):
        ops = original(self, mapping)
        return [replace(ops[0], evidence=Evidence('synthetic.multi', 1,
                (EvidenceRef('SNP_MAP_COMP', '1'), EvidenceRef('SNP_MAP_COMP', '2')))), *ops[1:]]

    monkeypatch.setattr(SemanticModel, 'operations_of', multi_origins)
    body = client.get('/api/model/mapping-source', params={'snapshot': snap(client), 'mapping': 1}).json()
    links = body['origin_links']
    assert {'source_id': 'odi:component:2', 'operation_id': 'odi:operation:1'} in links
    assert {'source_id': 'odi:component:2', 'operation_id': 'odi:operation:2'} in links


def test_source_edge_limit_reports_truncation(client, monkeypatch):
    import odiapi.api.representation as api
    monkeypatch.setattr(api, 'LIMITS', replace(LIMITS, max_graph_edges=1))
    s = snap(client)
    for path in ('mapping-source', 'graph'):
        body = client.get('/api/model/'+path, params={'snapshot': s, 'mapping': 1}).json()
        graph = body.get('graph', body)
        assert graph['truncated'] and graph['hidden_edges'] == 1 and len(graph['edges']) == 1


def test_source_node_limit_keeps_only_edges_with_returned_endpoints(client, monkeypatch):
    import odiapi.api.representation as api
    monkeypatch.setattr(api, 'LIMITS', replace(LIMITS, max_graph_nodes=1))
    body = client.get('/api/model/mapping-source', params={'snapshot': snap(client), 'mapping': 1}).json()
    assert body['graph']['hidden_nodes'] == 2 and body['graph']['truncated']
    assert body['graph']['edges'] == [] and len(body['components']) == 1
    assert len(body['origin_links']) == 1


def test_missing_evidence_never_creates_an_origin_link(client, monkeypatch):
    from odiapi.semantics.model import SemanticModel
    original = SemanticModel.operations_of
    monkeypatch.setattr(SemanticModel, 'operations_of', lambda self, mapping:
                        [replace(op, evidence=None) for op in original(self, mapping)])
    body = client.get('/api/model/mapping-source', params={'snapshot': snap(client), 'mapping': 1}).json()
    assert body['origin_links'] == [] and len(body['graph']['nodes']) == 3


def test_workspace_static_and_csp_are_additive(client):
    response = client.get('/workspace/')
    assert response.status_code == 200 and '/vendor/workspace.js' in response.text
    policy = response.headers['content-security-policy']
    assert "style-src-attr 'unsafe-inline'" in policy and "script-src 'self'" in policy
    assert "style-src 'self';" in policy and "object-src 'none'" in policy
    assert 'style-src-attr' not in client.get('/').headers['content-security-policy']
    assert client.get('/vendor/workspace.js').status_code == 200
