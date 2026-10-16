"""Authenticated, retained-snapshot browsing. No extra repository reads or arbitrary dataset/column selection."""
from collections import OrderedDict
from dataclasses import asdict
from hashlib import sha256
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from odiapi.contracts import (LIMITS, ContractError, Graph, GraphEdge, GraphNode, decode_cursor, encode_cursor,
                             to_dict)
from odiapi.api import atlas
from odiapi.snapshot import StaleSnapshot
from odiapi.workflow.bodies import REFERENCES as BODY_KINDS, body_status

# The extractor already allowlists non-credential metadata. Bodies remain unavailable until assembled explicitly.
REASON_TEXT = {'dangling_attribute_reference': 'A reference points to an attribute that is not in the snapshot',
    'unbound_reference': 'An expression placeholder has no matching reference row',
    'ambiguous_reference': 'Reference rows and expression text disagree',
    'unknown_dialect': 'The meaning of an expression depends on the SQL dialect',
    'parse_error': 'An expression could not be parsed',
    'property_encoding_unknown': 'A component property is kept but not interpreted',
    'opaque_component': 'A component type is not interpreted',
    'type_unknown': 'A data type could not be determined',
    'unsupported_syntax': 'Part of an expression is kept as raw text',
    'expression_too_large': 'An expression is larger than the supported size',
    'context_unresolved': 'A physical name could not be resolved in the context'}

OBJECT_DATASETS = {
    'project': 'wf_projects', 'folder': 'wf_folders', 'package': 'wf_packages', 'variable': 'wf_variables',
    'function': 'wf_functions', 'function_impl': 'wf_function_impls', 'procedure': 'wf_procedures',
    'scenario': 'wf_scenarios', 'load_plan': 'wf_load_plans', 'load_plan_step': 'wf_load_plan_steps',
    'mapping': 'wf_mappings',
}


def hierarchy_items(source):
    """Stored parent keys only. Cyclic/orphaned branches remain discoverable at the root with a reason."""
    nodes = {}
    for kind in ('project', 'folder', 'package', 'variable', 'function', 'procedure', 'mapping'):
        for row in source.detail.get(OBJECT_DATASETS[kind], ()):
            ident = f'odi:{kind}:{row["id"]}'
            parent = None
            if kind == 'folder' and row.get('parent_id') is not None:
                parent = f'odi:folder:{row["parent_id"]}'
            elif kind != 'project' and row.get('folder_id') is not None:
                parent = f'odi:folder:{row["folder_id"]}'
            elif kind != 'project' and row.get('project_id') is not None:
                parent = f'odi:project:{row["project_id"]}'
            nodes[ident] = {'id': ident, 'kind': kind, 'name': str(row.get('name') or ''),
                            'source_parent': parent, 'metadata': dict(row)}
    for ident, node in nodes.items():
        current, seen, reason = ident, set(), None
        while current:
            if current in seen:
                reason = 'cyclic_parent_chain'
                break
            if current not in nodes:
                reason = 'missing_parent'
                break
            seen.add(current)
            current = nodes[current]['source_parent']
        node['relation_state'] = reason or 'stored_parent_keys'
        node['browse_parent'] = None if reason else node['source_parent']
    return nodes


def browse_router(lineage: Any, current_user: Callable) -> APIRouter:
    router = APIRouter(prefix='/api/model', tags=['browse'], dependencies=[Depends(current_user)])

    def published(snapshot):
        try:
            return lineage.get(snapshot)
        except StaleSnapshot:
            raise HTTPException(409, 'snapshot is no longer available; reload from the current one') from None

    def page(items, snapshot, context, limit, cursor):
        context = sha256(context.encode()).hexdigest()  # bounded opaque cursor even for long Unicode filters
        try:
            start = decode_cursor(cursor, snapshot, context) if cursor else 0
        except ContractError:
            raise HTTPException(409, 'page cursor is no longer valid; restart this search') from None
        return {'snapshot_id': snapshot, 'items': items[start:start+limit], 'total': len(items),
                'next_cursor': encode_cursor(snapshot, start+limit, context) if start+limit < len(items) else None}

    @router.get('/hierarchy')
    def hierarchy(snapshot: str = Query(..., min_length=1, max_length=100),
                  parent: str = Query('', max_length=200), limit: int = Query(50, ge=1, le=LIMITS.max_page_size),
                  cursor: str = Query('', max_length=400)):
        source = published(snapshot).source
        nodes = hierarchy_items(source)
        if parent and (parent not in nodes or nodes[parent]['kind'] not in ('project', 'folder')):
            raise HTTPException(404, 'unknown hierarchy container')
        rows = sorted((n for n in nodes.values() if (n['browse_parent'] or '') == parent),
                      key=lambda n: (n['kind'], n['name'], n['id']))
        result = page(rows, snapshot, 'hierarchy:'+parent, limit, cursor)
        result.update(parent=parent or None,
                      unavailable={d: list(v) for d, v in source.missing.items() if d in OBJECT_DATASETS.values()},
                      limits=([] if 'wf_mappings' in source.detail else ['mapping_folder_not_collected'])
                      + ([] if body_status(source.detail, source.missing) is not None else ['bodies_not_collected']))
        return result


    @router.get('/overview')
    def overview(snapshot: str = Query(..., min_length=1, max_length=100)):
        """Entry summary of the represented objects: where to start and where to look closer (no scores)."""
        from collections import Counter
        from odiapi.contracts import Dimension
        published(snapshot)
        model = lineage.model(snapshot)
        rank = {'known': 0, 'not_applicable': 0, 'partial': 1, 'unknown': 2, 'unsupported': 3}
        worst: dict[int, str] = {}
        for oid, op in model.operations.items():
            mid = model.mapping_of.get(oid)
            state = op.quality.get(Dimension.SEMANTIC_COVERAGE).value
            if mid is not None and rank.get(state, 2) >= rank.get(worst.get(mid, 'known'), 0):
                worst[mid] = state
        start = [{'id': mid, 'name': m['name'], 'operations': m['operations'], 'status': worst.get(mid, 'unknown')}
                 for mid, m in sorted(model.mappings.items(), key=lambda kv: (-kv[1]['operations'], kv[1]['name'], kv[0]))[:6]]
        counts: Counter = Counter()
        example: dict[str, tuple[int, str]] = {}

        def note(reason, mid):
            counts[reason] += 1
            if mid is not None and reason not in example:
                example[reason] = (mid, model.mappings.get(mid, {}).get('name', ''))
        for oid, op in model.operations.items():
            for r in op.quality.reasons:
                note(r.value, model.mapping_of.get(oid))
        for eid, ex in model.expressions.items():
            for r in ex.quality.reasons:
                note(r.value, model.mapping_of.get(model.operation_of.get(eid)))
        review = [{'reason': r, 'text': REASON_TEXT.get(r, r.replace('_', ' ')), 'count': n,
                   'mapping_id': example[r][0] if r in example else None,
                   'mapping_name': example[r][1] if r in example else None}
                  for r, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]]
        steps = model.workflow.inventory.get('step', {}).get('represented', 0) if model.workflow else 0
        return {'snapshot_id': snapshot, 'scope': 'represented_objects_only',
                'totals': {'mappings': len(model.mappings), 'operations': len(model.operations),
                           'datastores': len(model.tables), 'workflow_steps': steps,
                           'review_items': sum(counts.values())},
                'start': start, 'review': review}

    @router.get('/quality/mappings')
    def quality_by_mapping(snapshot: str = Query(..., min_length=1, max_length=100),
                           limit: int = Query(50, ge=1, le=LIMITS.max_page_size),
                           cursor: str = Query('', max_length=400)):
        """Per mapping and per dimension, how many represented operations have each state. Never one score."""
        from collections import Counter
        from odiapi.contracts import Dimension
        published(snapshot)
        model = lineage.model(snapshot)
        counts: dict[int, dict[str, Counter]] = {}
        for oid, op in model.operations.items():
            mid = model.mapping_of.get(oid)
            if mid is None:
                continue
            per = counts.setdefault(mid, {dim.value: Counter() for dim in Dimension})
            for dim in Dimension:
                per[dim.value][op.quality.get(dim).value] += 1
        rows = [{'id': mid, 'name': m['name'], 'operations': m['operations'],
                 'states': {d: dict(sorted(c.items())) for d, c in counts.get(mid, {}).items()}}
                for mid, m in sorted(model.mappings.items(), key=lambda kv: (kv[1]['name'], kv[0]))]
        result = page(rows, snapshot, 'quality:mappings', limit, cursor)
        result.update(scope='represented_operations_only', validation='not_production_assurance')
        return result


    atlas_cache: OrderedDict = OrderedDict()

    def atlas_of(snapshot):
        data = published(snapshot)
        if snapshot not in atlas_cache:
            index = atlas.build_index(hierarchy_items(data.source), atlas.mapping_stats(lineage.model(snapshot)))
            index.links, index.flow_stats = atlas.mapping_links(data.tables)
            atlas_cache[snapshot] = index
            while len(atlas_cache) > 2:
                atlas_cache.popitem(last=False)
        return atlas_cache[snapshot]


    wf_cache: OrderedDict = OrderedDict()

    def workflow_of(snapshot):
        index = atlas_of(snapshot)
        if snapshot not in wf_cache:
            wf_cache[snapshot] = atlas.build_workflow_index(index, lineage.model(snapshot).workflow)
            while len(wf_cache) > 2:
                wf_cache.popitem(last=False)
        return index, wf_cache[snapshot]

    def workflow_children(snapshot, parent, lens, limit, cursor):
        index, wf = workflow_of(snapshot)
        data = published(snapshot)
        model = lineage.model(snapshot)
        detail = data.source.detail
        plans = list(detail.get('wf_load_plans', ()))
        steps_of = model.workflow.load_plan_steps
        base = {'snapshot_id': snapshot, 'parent': parent or None, 'lens': lens, 'edges': [], 'truncated': False}

        def done(rows, path, edges=None, truncated=False, note=None):
            result = page(rows, snapshot, 'atlas-wf:' + parent, limit, cursor)
            result.update(base, edges=edges or [], truncated=truncated, path=path)
            if note:
                result['note'] = note
            return result
        lp_path = [{'id': atlas.LOAD_PLANS, 'name': 'Load plans', 'kind': 'load_plans'}]
        if not parent:
            rows = [atlas.workflow_item(index, wf, i) for i in wf.children.get('', [])]
            if plans:
                rows.append(atlas.load_plans_item(plans, steps_of))
            return done(rows, [])
        if parent == atlas.LOAD_PLANS:
            return done(atlas.load_plan_items(plans, steps_of), lp_path)
        if parent.startswith('odi:load_plan:'):
            pid = int(parent.rsplit(':', 1)[1]) if parent.rsplit(':', 1)[1].isdigit() else -1
            if pid not in {int(p['id']) for p in plans}:
                raise HTTPException(404, 'unknown container')
            rows = atlas.load_plan_step_items(pid, None, list(steps_of.get(pid, ())))
            return done(rows, lp_path + [{'id': parent, 'name': next(str(p.get('name') or '') for p in plans
                                                                       if int(p['id']) == pid), 'kind': 'load_plan'}])
        if parent.startswith('odi:load_plan_step:'):
            sid = int(parent.rsplit(':', 1)[1]) if parent.rsplit(':', 1)[1].isdigit() else -1
            for pid, rows in steps_of.items():
                match = next((r for r in rows if int(r['id']) == sid), None)
                if match is not None:
                    break
            else:
                raise HTTPException(404, 'unknown container')
            items = atlas.load_plan_step_items(pid, sid, list(steps_of[pid]))
            plan = next(p for p in plans if int(p['id']) == pid)
            return done(items, lp_path + [{'id': f'odi:load_plan:{pid}', 'name': str(plan.get('name') or ''),
                                           'kind': 'load_plan'}, {'id': parent, 'name': str(match.get('name') or ''),
                                                                   'kind': 'load_plan_step'}])
        if parent not in index.nodes or index.nodes[parent]['kind'] not in ('project', 'folder', 'package'):
            raise HTTPException(404, 'unknown container')
        path = atlas.path_of(index, parent) + [{'id': parent, 'name': index.nodes[parent]['name'],
                                                 'kind': index.nodes[parent]['kind']}]
        if index.nodes[parent]['kind'] == 'package':
            pid = int(parent.rsplit(':', 1)[1])
            items, edges, truncated = atlas.package_steps(model.workflow, detail, index, pid, LIMITS.max_graph_nodes)
            note = None if items else 'This package has no steps in the snapshot.'
            return {**base, 'items': items, 'edges': edges, 'total': len(items), 'next_cursor': None,
                    'truncated': truncated, 'path': path, **({'note': note} if note else {})}
        return done([atlas.workflow_item(index, wf, i) for i in wf.children.get(parent, [])], path)

    def workflow_search(snapshot, q, limit):
        index, _ = workflow_of(snapshot)
        needle = q.casefold()
        hits = [{'id': i, 'kind': n['kind'], 'name': n['name'], 'path': [p['id'] for p in atlas.path_of(index, i)]}
                for i, n in index.nodes.items() if n['kind'] in ('project', 'folder', 'package')
                and needle in n['name'].casefold()]
        for p in published(snapshot).source.detail.get('wf_load_plans', ()):
            if needle in str(p.get('name') or '').casefold():
                hits.append({'id': f"odi:load_plan:{p['id']}", 'kind': 'load_plan', 'name': str(p.get('name') or ''),
                             'path': [atlas.LOAD_PLANS]})
        hits.sort(key=lambda h: (h['name'].casefold(), h['id']))
        return hits[:limit]

    @router.get('/atlas')
    def atlas_children(snapshot: str = Query(..., min_length=1, max_length=100),
                       parent: str = Query('', max_length=200), lens: str = Query('structure', pattern='^(structure|workflow)$'),
                       limit: int = Query(100, ge=1, le=LIMITS.max_page_size), cursor: str = Query('', max_length=400)):
        """Children of one container (project, folder, mapping) for the progressive overview. Structure lens only."""
        if lens == 'workflow':
            return workflow_children(snapshot, parent, lens, limit, cursor)
        index = atlas_of(snapshot)
        if parent.startswith('odi:mapping:') and parent in index.nodes:
            model = lineage.model(snapshot)
            mid = int(parent.rsplit(':', 1)[1])
            if mid not in model.mappings:
                return {'snapshot_id': snapshot, 'parent': parent, 'lens': lens, 'items': [], 'edges': [], 'total': 0,
                        'next_cursor': None, 'truncated': False, 'path': atlas.path_of(index, parent),
                        'note': 'This mapping has no components in the snapshot.'}
            items, edges, truncated = atlas.operations_of(model, mid, LIMITS.max_graph_nodes)
            return {'snapshot_id': snapshot, 'parent': parent, 'lens': lens, 'items': items, 'edges': edges,
                    'total': len(items), 'next_cursor': None, 'truncated': truncated,
                    'path': atlas.path_of(index, parent) + [{'id': parent, 'name': index.nodes[parent]['name'],
                                                              'kind': 'mapping'}]}
        if parent and (parent not in index.nodes or index.nodes[parent]['kind'] not in ('project', 'folder')):
            raise HTTPException(404, 'unknown container')
        rows = [atlas.item(index, i) for i in index.children.get(parent, [])]
        result = page(rows, snapshot, 'atlas:' + parent, limit, cursor)
        path = (atlas.path_of(index, parent) + [{'id': parent, 'name': index.nodes[parent]['name'],
                                                  'kind': index.nodes[parent]['kind']}]) if parent else []
        result.update(parent=parent or None, lens=lens, edges=[], truncated=False, path=path)
        return result


    @router.get('/atlas/flows')
    def atlas_flows(snapshot: str = Query(..., min_length=1, max_length=100),
                    visible: str = Query('', max_length=30000)):
        """Resolved links between the visible nodes, aggregated; name-only and opaque edges are only counted."""
        index = atlas_of(snapshot)
        ids = {i for i in visible.split(',')[:600] if i in index.nodes}
        return {'snapshot_id': snapshot, 'lens': 'dataflow', 'interpretation': 'resolved_dataset_links_not_execution',
                **atlas.flows_between(index, ids, LIMITS.max_graph_edges)}

    @router.get('/atlas/flows/detail')
    def atlas_flow_detail(snapshot: str = Query(..., min_length=1, max_length=100),
                          source: str = Query(..., max_length=200), target: str = Query(..., max_length=200),
                          limit: int = Query(30, ge=1, le=100)):
        index = atlas_of(snapshot)
        if source not in index.nodes or target not in index.nodes:
            raise HTTPException(404, 'unknown container')
        return {'snapshot_id': snapshot, 'source': source, 'target': target, **atlas.flow_detail(index, source, target, limit)}

    @router.get('/atlas/search')
    def atlas_search(snapshot: str = Query(..., min_length=1, max_length=100),
                     q: str = Query(..., min_length=2, max_length=100), limit: int = Query(20, ge=1, le=50),
                     lens: str = Query('structure', pattern='^(structure|workflow)$')):
        if lens == 'workflow':
            return {'snapshot_id': snapshot, 'items': workflow_search(snapshot, q, limit)}
        index = atlas_of(snapshot)
        return {'snapshot_id': snapshot, 'items': atlas.search(index, q, limit)}

    @router.get('/quality')
    def quality(snapshot: str = Query(..., min_length=1, max_length=100),
                limit: int = Query(50, ge=1, le=LIMITS.max_page_size), cursor: str = Query('', max_length=400),
                mapping: int | None = Query(None, ge=0)):
        from collections import Counter
        from odiapi.contracts import Dimension
        published(snapshot)  # fail safely before model access
        model = lineage.model(snapshot)
        if mapping is not None and mapping not in model.mappings:
            raise HTTPException(404, 'unknown mapping')
        operations = sorted((o for o in model.operations.values()
                             if mapping is None or model.mapping_of.get(o.id) == mapping), key=lambda o: o.id)
        summary = {dim.value: dict(sorted(Counter(o.quality.get(dim).value for o in operations).items()))
                   for dim in Dimension}
        rows = [{'id': o.id, 'name': model.labels.get(o.id, ''), 'mapping_id': model.mapping_of.get(o.id),
                 'kind': o.kind, 'quality': to_dict(o.quality)} for o in operations]
        result = page(rows, snapshot, f'quality:operations:{mapping}', limit, cursor)
        result.update(summary=summary, mapping=mapping, scope='represented_operations_only',
                      validation='not_production_assurance')
        return result

    @router.get('/objects')
    def objects(snapshot: str = Query(..., min_length=1, max_length=100),
                kind: str = Query(..., max_length=30), q: str = Query('', max_length=200),
                limit: int = Query(50, ge=1, le=LIMITS.max_page_size), cursor: str = Query('', max_length=400)):
        source = published(snapshot).source
        dataset = OBJECT_DATASETS.get(kind)
        if dataset is None:
            raise HTTPException(422, 'unsupported object kind')
        rows = [dict(r) for r in source.detail.get(dataset, ()) if q.casefold() in str(r.get('name', '')).casefold()]
        rows.sort(key=lambda r: int(r['id']))
        bodies = body_status(source.detail, source.missing) if kind in BODY_KINDS else None
        availability = 'not_applicable' if kind not in BODY_KINDS else 'not_collected' if bodies is None else 'available'
        result = page(rows, snapshot, f'{kind}:{q.casefold()}', limit, cursor)
        if bodies is not None:
            for item in result['items']:
                entry = bodies['objects'].get((kind, int(item['id'])))
                item['body'] = {'state': entry['state'], 'reasons': entry['reasons']} if entry else {'state': 'no_reference'}
        result.update(kind=kind, availability='unavailable' if dataset in source.missing else 'available',
                      reasons=list(source.missing.get(dataset, ())), body_availability=availability)
        return result

    @router.get('/bodies')
    def bodies_summary(snapshot: str = Query(..., min_length=1, max_length=100)):
        source = published(snapshot).source
        status = body_status(source.detail, source.missing)
        return {'snapshot_id': snapshot, 'availability': 'not_collected' if status is None else 'available',
                'counts': status['counts'] if status else {}, 'scope': 'states_only_no_text_no_ordering'}

    @router.get('/load-plan')
    def load_plan(snapshot: str = Query(..., min_length=1, max_length=100), plan: int = Query(..., ge=0)):
        data = published(snapshot)
        plans = {int(r['id']): r for r in data.source.detail.get('wf_load_plans', ())}
        if plan not in plans:
            raise HTTPException(404, 'unknown load plan')
        steps = sorted(lineage.model(snapshot).workflow.load_plan_steps.get(plan, ()),
                       key=lambda r: (int(r.get('position') or 0), int(r['id'])))
        all_ids = {int(r['id']) for r in steps}
        parent_of = {int(r['id']): int(r['parent_id']) if r.get('parent_id') is not None else None for r in steps}
        shown = steps[:max(0, LIMITS.max_graph_nodes-1)]
        ids = {int(r['id']) for r in shown}
        root = f'odi:load_plan:{plan}'
        nodes = (GraphNode(root, 'odi_object', str(plans[plan].get('name') or ''), source_id=root),)+tuple(
            GraphNode(f"odi:load_plan_step:{r['id']}", 'workflow_step', str(r.get('name') or ''),
                      source_id=f"odi:load_plan_step:{r['id']}") for r in shown)
        edges, issues = [], []
        for r in shown:
            ident, parent = int(r['id']), parent_of[int(r['id'])]
            current, seen = ident, set()
            while current is not None and current in all_ids and current not in seen:
                seen.add(current); current = parent_of[current]
            if current in seen:
                issues.append({'id': ident, 'reason': 'cyclic_parent_chain'})
            if parent is None or parent in ids:
                edges.append(GraphEdge(str(ident), root if parent is None else f'odi:load_plan_step:{parent}',
                                       f'odi:load_plan_step:{ident}', 'contains', label='contains'))
            else:
                issues.append({'id': ident, 'reason': 'parent_hidden_by_limit' if parent in all_ids else 'missing_parent'})
        graph = Graph(snapshot, root, nodes, tuple(edges[:LIMITS.max_graph_edges]),
                      len(shown)<len(steps) or len(edges)>LIMITS.max_graph_edges,
                      len(steps)-len(shown), max(0,len(edges)-LIMITS.max_graph_edges))
        return {'snapshot_id': snapshot, 'plan': dict(plans[plan]), 'graph': to_dict(graph), 'steps': shown,
                'issues': issues, 'interpretation': 'stored_containment_not_execution_order'}

    @router.get('/lineage/tables')
    def tables(snapshot: str = Query(..., min_length=1, max_length=100), q: str = Query('', max_length=200),
               limit: int = Query(50, ge=1, le=LIMITS.max_page_size), cursor: str = Query('', max_length=400)):
        data = published(snapshot).tables
        rows = [asdict(n) for n in sorted(data.nodes.values(), key=lambda n: n.key)
                if q.casefold() in n.key.casefold()]
        return page(rows, snapshot, 'tables:'+q.casefold(), limit, cursor)

    def bounded(snapshot, root, rows, flows, was_truncated, column=False):
        # Keep the root even if it is not lexicographically among the first nodes.
        ordered = sorted(rows, key=lambda r: (r.key != root, r.key))
        shown = ordered[:LIMITS.max_graph_nodes]
        ids = {r.key for r in shown}
        eligible = [f for f in flows if f.source in ids and f.target in ids]
        edges = tuple(GraphEdge(str(i), f.source, f.target, 'direct',
                                label=(f.subtype if column else f.confidence))
                      for i, f in enumerate(eligible[:LIMITS.max_graph_edges]))
        omitted_nodes, omitted_edges = len(rows)-len(shown), len(flows)-len(edges)
        graph = Graph(snapshot, root, tuple(GraphNode(r.key, 'column' if column else 'dataset', r.key,
                      source_id=r.key) for r in shown), edges,
                      was_truncated or omitted_nodes > 0 or omitted_edges > 0, omitted_nodes, omitted_edges)
        return {'snapshot_id': snapshot, 'graph': to_dict(graph), 'items': [asdict(r) for r in shown],
                'flows': [asdict(f) for f in eligible[:LIMITS.max_graph_edges]],
                'traversal_limited': was_truncated}

    @router.get('/lineage/graph')
    def graph(snapshot: str = Query(..., min_length=1, max_length=100),
              key: str = Query(..., min_length=1, max_length=300),
              direction: str = Query('both', pattern='^(upstream|downstream|both)$'),
              depth: int = Query(3, ge=1, le=LIMITS.max_depth)):
        data = published(snapshot).tables
        parts = []
        try:
            root = data.resolve_key(key)
            for side in ('upstream', 'downstream'):
                if direction in (side, 'both'):
                    parts.append(getattr(data, side)(root, depth, LIMITS.max_graph_edges))
        except KeyError:
            raise HTTPException(404, 'unknown dataset') from None
        nodes = {n.key: n for p in parts for n in p.nodes}
        flows = {(f.source, f.target, f.mapping_id): f for p in parts for f in p.edges}
        result = bounded(snapshot, root, list(nodes.values()), sorted(flows.values(),
                         key=lambda f: (f.source, f.target, f.mapping_id)), any(p.truncated for p in parts))
        result.update(direction=direction, depth=depth, interpretation='possible_dependency_not_execution')
        return result

    @router.get('/lineage/columns')
    def columns(snapshot: str = Query(..., min_length=1, max_length=100),
                table: str = Query(..., min_length=1, max_length=300),
                limit: int = Query(50, ge=1, le=LIMITS.max_page_size), cursor: str = Query('', max_length=400)):
        data = published(snapshot)
        try:
            key = data.tables.resolve_key(table)
        except KeyError:
            raise HTTPException(404, 'unknown dataset') from None
        node = data.tables.nodes[key]
        rows = data.columns.columns_of(node.table_id, key) if node.table_id is not None else []
        result = page(rows, snapshot, 'columns:'+key, limit, cursor)
        conditions = data.columns.conditions_of(key)
        result.update(table=key, resolved=node.resolved,
                      conditions=[asdict(f) for f in conditions[:LIMITS.max_provenance_edges]],
                      conditions_truncated=len(conditions) > LIMITS.max_provenance_edges)
        return result

    @router.get('/lineage/column-graph')
    def column_graph(snapshot: str = Query(..., min_length=1, max_length=100),
                     key: str = Query(..., min_length=1, max_length=400),
                     direction: str = Query('both', pattern='^(upstream|downstream|both)$'),
                     depth: int = Query(3, ge=1, le=LIMITS.max_depth)):
        data = published(snapshot)
        cols = data.columns
        try:
            root = cols.resolve_key(key)
        except KeyError:
            # A known column with no flow is valid, but arbitrary user text must not invent a resolved node.
            known = {r['key'] for t in data.tables.nodes.values() if t.table_id is not None
                     for r in cols.columns_of(t.table_id, t.key)}
            if key not in known:
                raise HTTPException(404, 'unknown column') from None
            root = key
        parts = [getattr(cols, side)(root, depth, LIMITS.max_graph_edges)
                 for side in ('upstream', 'downstream') if direction in (side, 'both')]
        nodes = {n.key: n for p in parts for n in p.nodes}
        flows = {(f.source, f.target, f.mapping_id, f.kind, f.subtype): f for p in parts for f in p.flows}
        result = bounded(snapshot, root, list(nodes.values()), sorted(flows.values(),
                         key=lambda f: (f.source, f.target, f.mapping_id, f.kind, f.subtype)),
                         any(p.truncated for p in parts), column=True)
        result.update(direction=direction, depth=depth,
                      completeness={n['key']: cols.completeness.get(n['key']) for n in result['items']},
                      interpretation='possible_dependency_not_execution')
        return result

    return router
