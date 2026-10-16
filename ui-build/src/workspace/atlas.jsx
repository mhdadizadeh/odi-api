import React, {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState} from 'react';
import {ReactFlow, Background, Controls, Handle, Position, MarkerType} from '@xyflow/react';
import ELK from 'elkjs/lib/elk-api';
import {createApiProvider} from './provider.js';
import {Button, Failure, useRead} from './common.jsx';

/** Atlas (ADR 0036): the repository as collapsed containers that open level by level. Structure lens only.
 *  Summaries are inventories of descendants; they are never scores. State lives in memory only. */
const api = createApiProvider();
const MAX_VISIBLE = 250;
const STATUS = {known: 'Known', partial: 'Partial', unknown: 'Not determined', unsupported: 'Unsupported',
  no_content: 'No content in snapshot'};
const SEGMENTS = ['known', 'partial', 'unknown', 'unsupported', 'no_content'];
const Ctx = createContext(null);
let elk;

const plural = (n, word) => n + ' ' + word + (n === 1 ? '' : 's');
const LEAVES = new Set(['operation', 'step']);
function meta(item) {
  const c = item.counts || {};
  const limits = item.review ? ' · ' + plural(item.review, 'limit') + ' recorded' : '';
  if (item.kind === 'operation') return item.op_kind + ' · ' + plural(item.ports || 0, 'port') + limits;
  if (item.kind === 'mapping') return plural(c.operations || 0, 'operation') + limits;
  if (item.kind === 'step') return (item.raw_type || 'type not stored') + ' · ' + (item.invokes
    ? 'runs ' + (item.invokes_name || item.invokes) : 'runs nothing recorded') + limits;
  if (item.kind === 'package') return plural(c.steps || 0, 'step') + limits;
  if (item.kind === 'load_plans') return plural(c.load_plans || 0, 'load plan') + ' · ' + plural(c.steps || 0, 'step');
  if (item.kind === 'load_plan') return plural(c.steps || 0, 'step');
  if (item.kind === 'load_plan_step') return (item.raw_type || 'type not stored') + (item.scenario ? ' · scenario ' + item.scenario : '')
    + (String(item.enabled) === '0' ? ' · disabled' : '') + (c.steps ? ' · ' + plural(c.steps, 'child step') : '');
  if (c.packages !== undefined) return plural(c.packages, 'package') + ' · ' + plural(c.steps || 0, 'step') + limits;
  return plural(c.mappings, 'mapping') + ' (' + c.with_content + ' with content) · ' + plural(c.operations, 'operation')
    + (c.artifacts ? ' · ' + plural(c.artifacts, 'artifact') : '') + limits;
}
const statusText = item => (item.status === 'no_content' && ['package', 'load_plan'].includes(item.kind))
  ? 'No steps in snapshot' : (STATUS[item.status] || item.status);
const unitOf = item => (item.counts && item.counts.packages !== undefined) || item.kind === 'load_plans' ? 'Packages' : 'Mappings';

function Bar({statuses, unit = 'Mappings'}) {
  const total = Object.values(statuses || {}).reduce((a, b) => a + b, 0);
  if (!total) return null;
  const text = SEGMENTS.filter(s => statuses[s]).map(s => statuses[s] + ' ' + (STATUS[s] || s).toLowerCase()).join(', ');
  return <div className="atlas-bar" role="img" aria-label={unit + ' by state: ' + text} title={text}>
    {SEGMENTS.filter(s => statuses[s]).map(s => <span key={s} className={'seg seg-' + s} style={{width: (100 * statuses[s] / total) + '%'}}/>)}</div>;
}

function Head({item, expanded}) {
  const c = useContext(Ctx);
  return <div className="atlas-head" onClick={() => c.select(item)} onDoubleClick={() => c.focusOn(item)}>
    {item.expandable && <button className="atlas-toggle nodrag" aria-expanded={expanded}
      aria-label={(expanded ? 'Collapse ' : 'Expand ') + (item.name || item.kind)}
      onClick={e => {e.stopPropagation(); c.toggle(item);}}>{expanded ? '▾' : '▸'}</button>}
    <div className="atlas-title"><span className="node-kind">{item.kind}</span><strong title={item.name}>{item.name || '(unnamed)'}</strong></div>
    <span className={'chip chip-' + item.status}>{statusText(item)}</span></div>;
}
const SIDE_POS = {r: Position.Right, l: Position.Left, t: Position.Top, b: Position.Bottom};
/** Invisible handles on every side so overlay links can leave and enter on the sides that face each other. */
function Sides() {
  return <>{Object.entries(SIDE_POS).flatMap(([k, pos]) => [
    <Handle key={'s' + k} id={'s' + k} type="source" position={pos} isConnectable={false}/>,
    <Handle key={'t' + k} id={'t' + k} type="target" position={pos} isConnectable={false}/>])}</>;
}
/** Which sides face each other, from absolute boxes (nodes inside groups carry parent-relative positions). */
function sidesFor(from, to) {
  if (from.x + from.w <= to.x) return ['sr', 'tl'];
  if (to.x + to.w <= from.x) return ['sl', 'tr'];
  if (from.y + from.h <= to.y) return ['sb', 'tt'];
  if (to.y + to.h <= from.y) return ['st', 'tb'];
  return ['sr', 'tl'];
}
function boxesOf(nodes) {
  const byId = new Map(nodes.map(n => [n.id, n])), out = new Map();
  const abs = n => {
    if (out.has(n.id)) return out.get(n.id);
    const parent = n.parentId ? abs(byId.get(n.parentId)) : {x: 0, y: 0};
    const box = {x: parent.x + n.position.x, y: parent.y + n.position.y, w: n.style.width, h: n.style.height};
    out.set(n.id, box);
    return box;
  };
  nodes.forEach(abs);
  return out;
}
function CardNode({data}) {
  const c = useContext(Ctx), item = data.item;
  const heat = c.qualityOn ? ' atlas-heat atlas-heat-' + item.status : '';
  return <div className={'atlas-card' + heat + (c.selected === item.id ? ' selected' : '')}>
    <Sides/>
    <Head item={item} expanded={data.expanded}/><p className="atlas-meta">{meta(item)}</p><Bar statuses={item.statuses} unit={unitOf(item)}/></div>;
}
function GroupNode({data}) {
  const c = useContext(Ctx), item = data.item;
  const heat = c.qualityOn ? ' atlas-heat atlas-heat-' + item.status : '';
  return <div className={'atlas-group' + heat + (c.selected === item.id ? ' selected' : '')}>
    <Sides/>
    <Head item={item} expanded/><p className="atlas-meta">{meta(item)}</p></div>;
}
function OpNode({data}) {
  const c = useContext(Ctx), item = data.item;
  const heat = c.qualityOn ? ' atlas-heat atlas-heat-' + item.status : '';
  return <div className={'atlas-card atlas-op' + heat + (c.selected === item.id ? ' selected' : '')} onClick={() => c.select(item)}>
    <Handle type="target" position={Position.Left} isConnectable={false}/>
    <Head item={item} expanded={false}/><p className="atlas-meta">{meta(item)}</p>
    <Handle type="source" position={Position.Right} isConnectable={false}/></div>;
}
function MoreNode({data}) {
  const c = useContext(Ctx);
  return <button className="button atlas-more nodrag" onClick={() => c.more(data.more.parentKey)}>
    Load more ({data.more.shown} of {data.more.total})</button>;
}
const nodeTypes = {atlasCard: CardNode, atlasGroup: GroupNode, atlasOp: OpNode, atlasMore: MoreNode};
const KO_STYLE = {stroke: '#b3261e', strokeDasharray: '5 3'};

function ExprTree({node, depth = 0}) {
  if (!node) return <p className="muted">No structured tree is available.</p>;
  if (depth >= 64) return <li>Tree display depth limit reached.</li>;
  return <li><strong>{node.kind}</strong>{node.value != null ? ' ' + node.value : ''}
    {node.binding && <code> → {node.binding}</code>}
    {node.children?.length > 0 && <ol className="live-tree">{node.children.map((n, i) => <ExprTree key={i} node={n} depth={depth + 1}/>)}</ol>}
  </li>;
}

function AtlasExpressionDetail({snapshot, id, onReload, onExpired}) {
  const state = useRead(snapshot + ':atlas-expression:' + id, signal => api.expression(snapshot, id, signal));
  const ex = state.data?.expression;
  return <section className="atlas-expression-detail" aria-label="Atlas expression detail">
    {state.pending && <p role="status">Loading expression…</p>}
    <Failure error={state.error} onReload={onReload} onExpired={onExpired}/>
    {ex && <><p><strong>Original expression</strong> · {ex.raw_state}</p>
      <pre aria-label="Atlas original expression">{ex.raw ?? '(text missing)'}</pre>
      <p className="small muted">Dialect: {ex.dialect || 'not established'} · owner: {ex.owner}</p>
      <h4>Ordered expression tree</h4>{ex.tree ? <ol className="live-tree"><ExprTree node={ex.tree}/></ol>
        : <p className="muted">No structured tree is available; the original text remains unchanged.</p>}</>}
  </section>;
}

function AtlasOperationDetail({item, snapshot, onReload, onExpired}) {
  const [open, setOpen] = useState(false), [expression, setExpression] = useState('');
  const state = useRead(open ? snapshot + ':atlas-operation:' + item.id : '', signal => Promise.all([
    api.operation(snapshot, item.id, signal), api.source(snapshot, item.mapping_id, signal)]));
  const detail = state.data?.[0], source = state.data?.[1], op = detail?.operation;
  const groups = op ? [['Field expressions', op.field_expressions], ['Predicates', op.predicates],
    ['Grouping', op.grouping], ['Ordering', op.ordering]] : [];
  const expressionIds = [...new Set(groups.flatMap(([, ids]) => ids || []))];
  const expressionId = expressionIds.includes(expression) ? expression : expressionIds[0];
  const sourceIds = source ? source.origin_links.filter(l => l.operation_id === item.id).map(l => l.source_id) : [];
  const labels = new Map((source?.graph?.nodes || []).map(n => [n.id, n.label]));
  return <div className="atlas-operation-detail">
    <Button onClick={() => setOpen(!open)} aria-expanded={open}>{open ? 'Close field and expression detail' : 'Inspect fields and expressions'}</Button>
    {open && <section aria-label="Atlas operation fields and expressions">
      {state.pending && <p role="status">Loading operation detail…</p>}
      <Failure error={state.error} onReload={onReload} onExpired={onExpired}/>
      {op && <><h3>Stored fields</h3>
        <p className="small muted">Only native components linked to this operation by stored evidence are included. Names never create a link.</p>
        {source?.fields_availability === 'not_collected' && <p>Stored fields were not collected for this snapshot.</p>}
        {!sourceIds.length && source?.fields_availability !== 'not_collected' && <p>No evidence-linked native component supplies fields.</p>}
        {sourceIds.map(sid => <section key={sid} className="atlas-field-source"><h4>{labels.get(sid) || sid}</h4>
          {(source.fields?.[sid] || []).length ? <table className="live-table"><thead><tr><th>Port</th><th>Field</th><th>Stored type</th><th>Position</th></tr></thead>
            <tbody>{source.fields[sid].map((f, i) => <tr key={i}><td>{f.port} · {f.direction}</td><td>{f.name || '(unnamed)'}</td>
              <td>{f.type || 'not stored'}</td><td>{f.position ?? ''}</td></tr>)}</tbody></table> : <p className="muted">No stored fields for this component.</p>}
          {source.fields_truncated?.[sid] && <p role="status">More fields exist than the API limit; the remainder is not shown.</p>}</section>)}
        <h3>Expressions</h3>
        {!expressionIds.length ? <p>No expression IDs are supplied for this operation. This does not prove that it has no transformation.</p>
          : <><label>Expression<select value={expressionId} onChange={e => setExpression(e.target.value)}>
            {groups.flatMap(([label, ids]) => (ids || []).map(id => <option key={label + id} value={id}>{label} · {id}</option>))}</select></label>
            <AtlasExpressionDetail key={expressionId} snapshot={snapshot} id={expressionId} onReload={onReload} onExpired={onExpired}/></>}
      </>}
    </section>}
  </div>;
}

function visibleOf(tree, expanded, focus, byId) {
  const nodes = [], edges = [];
  const walk = (items, parent, depth) => items.forEach(item => {
    const open = expanded.has(item.id) && !!tree[item.id];
    nodes.push({item, parent, depth, expanded: open});
    if (open) {
      edges.push(...(tree[item.id].edges || []));
      walk(tree[item.id].items, item.id, depth + 1);
      if (tree[item.id].next_cursor) nodes.push({more: true, id: 'more:' + item.id, parentKey: item.id, parent: item.id,
        depth: depth + 1, shown: tree[item.id].items.length, total: tree[item.id].total});
    }
  });
  const roots = focus ? [byId.get(focus)].filter(Boolean) : (tree['']?.items || []);
  walk(roots, null, 0);
  if (!focus && tree['']?.next_cursor) nodes.push({more: true, id: 'more:', parentKey: '', parent: null, depth: 0,
    shown: tree[''].items.length, total: tree[''].total});
  return {nodes, edges};
}

async function layout(vis) {
  elk ??= new ELK({workerUrl: '/vendor/elk-worker.min.js'});
  const byParent = new Map();
  vis.nodes.forEach(n => {const k = n.parent || ''; if (!byParent.has(k)) byParent.set(k, []); byParent.get(k).push(n);});
  const idOf = n => n.more ? n.id : n.item.id;
  const toElk = n => {
    const id = idOf(n), kids = byParent.get(id);
    if (!n.more && n.expanded && kids && kids.length) {
      const ids = new Set(kids.filter(k => !k.more).map(k => k.item.id));
      const own = vis.edges.filter(e => ids.has(e.source) && ids.has(e.target));
      const options = own.length
        ? {'elk.algorithm': 'layered', 'elk.direction': 'RIGHT', 'elk.layered.spacing.nodeNodeBetweenLayers': '48', 'elk.spacing.nodeNode': '18'}
        : {'elk.algorithm': 'rectpacking', 'elk.aspectRatio': '1.9', 'elk.spacing.nodeNode': '16'};
      return {id, layoutOptions: {...options, 'elk.padding': '[top=84,left=14,bottom=14,right=14]'},
        children: kids.map(toElk), edges: own.map(e => ({id: e.id, sources: [e.source], targets: [e.target]}))};
    }
    if (n.more) return {id, width: 170, height: 40};
    return LEAVES.has(n.item.kind) ? {id, width: 260, height: 96} : {id, width: 270, height: 112};
  };
  const graph = {id: 'root', layoutOptions: {'elk.algorithm': 'rectpacking', 'elk.aspectRatio': '1.8',
    'elk.spacing.nodeNode': '20', 'elk.padding': '[top=10,left=10,bottom=10,right=10]'}, children: (byParent.get('') || []).map(toElk)};
  const result = await elk.layout(graph);
  const metaOf = new Map(vis.nodes.map(n => [idOf(n), n]));
  const nodes = [];
  const walk = (list, parentId) => list.forEach(l => {
    const n = metaOf.get(l.id);
    if (!n) return;
    const base = {id: l.id, position: {x: l.x || 0, y: l.y || 0}, draggable: false, style: {width: l.width, height: l.height}};
    if (parentId) {base.parentId = parentId; base.extent = 'parent';}
    if (l.children && l.children.length) {
      nodes.push({...base, type: 'atlasGroup', data: {item: n.item}});
      walk(l.children, l.id);
    } else nodes.push({...base, type: n.more ? 'atlasMore' : LEAVES.has(n.item.kind) ? 'atlasOp' : 'atlasCard',
      data: {item: n.item, expanded: n.expanded, more: n.more ? n : null}});
  });
  walk(result.children || [], null);
  return nodes;
}

function AtlasLens({lens, snapshot, onReload, onExpired, onOpenMapping}) {
  const apiLens = lens === 'workflow' ? 'workflow' : 'structure', flowsOn = lens === 'dataflow';
  const qualityOn = lens === 'quality';
  const treeRef = useRef({}), byId = useRef(new Map()), flow = useRef(null), fitSeen = useRef(0);
  const [tree, setTree] = useState({}), [expanded, setExpanded] = useState(() => new Set()), [focus, setFocus] = useState(null);
  const [selected, setSelected] = useState(null), [message, setMessage] = useState(''), [error, setError] = useState(null);
  const [laid, setLaid] = useState({nodes: [], token: 0}), [fit, setFit] = useState(1), [failed, setFailed] = useState(false);
  const [query, setQuery] = useState(''), [hits, setHits] = useState(null), [busy, setBusy] = useState(false);
  const vis = useMemo(() => visibleOf(tree, expanded, focus, byId.current), [tree, expanded, focus]);
  const visRef = useRef(vis); visRef.current = vis;
  const [flows, setFlows] = useState(null), [flowDetail, setFlowDetail] = useState(null);
  useEffect(() => {
    if (!flowsOn || !tree['']) return undefined;
    const ids = vis.nodes.filter(n => !n.more && n.item.kind !== 'operation').map(n => n.item.id);
    const ctl = new AbortController();
    const timer = setTimeout(() => api.atlasFlows(snapshot, ids, ctl.signal).then(setFlows).catch(e => {
      if (e.name === 'AbortError') return;
      if (e.status === 401) onExpired(); else setError(e);
    }), 150);
    return () => {clearTimeout(timer); ctl.abort();};
  }, [flowsOn, vis, snapshot, tree]);
  const openFlow = useCallback(async edge => {
    try {setFlowDetail({edge, ...(await api.atlasFlowDetail(snapshot, edge.source, edge.target))});}
    catch (e) {if (e.status === 401) onExpired(); else setError(e);}
  }, [snapshot]);

  const load = useCallback(async (parent, cursor = '', limit = 100) => {
    try {
      const body = await api.atlas(snapshot, parent, cursor, undefined, apiLens, limit);
      body.items.forEach(i => byId.current.set(i.id, i));
      const prev = treeRef.current[parent];
      const items = cursor && prev ? [...prev.items, ...body.items] : body.items;
      treeRef.current = {...treeRef.current, [parent]: {items, edges: body.edges || [], next_cursor: body.next_cursor,
        total: body.total, truncated: body.truncated, note: body.note, path: body.path}};
      setTree(treeRef.current);
      return body;
    } catch (e) {
      if (e.status === 401) onExpired(); else setError(e);
      throw e;
    }
  }, [snapshot, apiLens]);
  useEffect(() => {load('').catch(() => {});}, [load]);

  useEffect(() => {
    let alive = true;
    if (!tree['']) return undefined;
    layout(vis).then(nodes => {if (alive) {setFailed(false); setLaid(l => ({nodes, token: l.token + 1}));}})
      .catch(() => {if (alive) setFailed(true);});
    return () => {alive = false;};
  }, [vis]);
  useEffect(() => {
    if (flow.current && laid.token && fitSeen.current !== fit) {
      fitSeen.current = fit;
      setTimeout(() => flow.current && flow.current.fitView({padding: 0.15, maxZoom: 1.1, duration: 250}), 60);
    }
  }, [laid, fit]);

  const toggle = useCallback(async item => {
    if (expanded.has(item.id)) {
      setExpanded(prev => {const n = new Set(prev); n.delete(item.id); return n;}); setFit(f => f + 1);
      return;
    }
    if (!item.expandable) return;
    setBusy(true);
    try {
      const kids = treeRef.current[item.id] || await load(item.id);
      const added = kids.items.length + (kids.next_cursor ? 1 : 0);
      if (visRef.current.nodes.length + added > MAX_VISIBLE) {
        setMessage('Opening this would show more than ' + MAX_VISIBLE + ' items. Collapse another branch or focus this one first.');
        return;
      }
      setMessage('');
      setExpanded(prev => new Set(prev).add(item.id)); setFit(f => f + 1);
    } catch { /* shown by Failure */ } finally {setBusy(false);}
  }, [expanded, load]);
  const select = useCallback(item => setSelected(item.id), []);
  const focusOn = useCallback(async item => {
    if (!item.expandable) {setSelected(item.id); return;}
    try {
      if (!treeRef.current[item.id]) await load(item.id);
      setExpanded(prev => new Set(prev).add(item.id)); setFocus(item.id); setSelected(item.id); setMessage(''); setFit(f => f + 1);
    } catch { /* shown by Failure */ }
  }, [load]);
  const more = useCallback(async parentKey => {
    const available = MAX_VISIBLE - visRef.current.nodes.length;
    if (available <= 0) {
      setMessage('The ' + MAX_VISIBLE + '-item display limit is reached. Collapse another branch or focus one first.');
      return;
    }
    try {
      await load(parentKey, treeRef.current[parentKey].next_cursor, Math.min(100, available));
      setMessage(''); setFit(f => f + 1);
    } catch { /* shown by Failure */ }
  }, [load]);
  const open = useCallback(item => {
    if (item.kind === 'step') {onOpenMapping({id: Number(item.invokes.split(':')[2]), name: item.invokes_name || ''}); return;}
    const mapping = item.kind === 'mapping' ? item : byId.current.get('odi:mapping:' + item.mapping_id);
    onOpenMapping({id: item.mapping_id, name: mapping ? mapping.name : '', operations: mapping?.counts?.operations});
  }, [onOpenMapping]);
  const reveal = useCallback(async hit => {
    setBusy(true);
    try {
      const next = new Set(expanded);
      for (const pid of hit.path) {
        if (!treeRef.current[pid]) await load(pid);
        next.add(pid);
      }
      const last = hit.path.length ? hit.path[hit.path.length - 1] : '';
      if (!treeRef.current[last]) await load(last);
      while (!treeRef.current[last].items.some(i => i.id === hit.id) && treeRef.current[last].next_cursor) await load(last, treeRef.current[last].next_cursor);
      setExpanded(next); setFocus(null); setSelected(hit.id); setHits(null); setMessage(''); setFit(f => f + 1);
    } catch { /* shown by Failure */ } finally {setBusy(false);}
  }, [expanded, load]);
  async function runSearch(e) {
    e.preventDefault();
    if (query.trim().length < 2) {setMessage('Type at least two characters to search.'); return;}
    try {setHits((await api.atlasSearch(snapshot, query.trim(), undefined, apiLens)).items); setMessage('');}
    catch (err) {if (err.status === 401) onExpired(); else setError(err);}
  }
  const ctx = useMemo(() => ({selected, select, toggle, focusOn, more, open, qualityOn}), [selected, select, toggle, focusOn, more, open, qualityOn]);
  const current = selected ? byId.current.get(selected) : null;
  const focusItem = focus ? byId.current.get(focus) : null;
  const boxes = useMemo(() => boxesOf(laid.nodes), [laid]);
  const edges = useMemo(() => [...vis.edges.map(e => ({id: e.id, source: e.source, target: e.target, type: 'smoothstep',
    label: e.label, style: e.label === 'ko' ? KO_STYLE : undefined, markerEnd: {type: MarkerType.ArrowClosed}})),
    ...(flowsOn && flows ? flows.edges.filter(e => boxes.has(e.source) && boxes.has(e.target)).map(e => {
      const [sourceHandle, targetHandle] = sidesFor(boxes.get(e.source), boxes.get(e.target));
      return {id: e.id, source: e.source, sourceHandle, targetHandle,
      target: e.target, type: 'default', label: plural(e.links, 'link'), zIndex: 5, data: {flow: e},
      style: {stroke: '#0b6e8a', strokeWidth: 1.5 + Math.min(4, Math.log2(e.links + 1))}, markerEnd: {type: MarkerType.ArrowClosed}};}) : [])],
    [vis, flows, flowsOn, boxes]);

  const workflow = lens === 'workflow';
  return <div>
    <p className="muted">{workflow
      ? 'Packages, steps and load plans as they are stored. Containment and successors are shown as recorded; they are not an execution order or a schedule.'
      : flowsOn ? 'The same structure with links between mappings. A link is drawn only where one mapping writes a dataset and another reads it and both references resolve to the same stored datastore; names that merely look alike are never joined. A link is a possible dependency, not proof that data moved.'
      : qualityOn ? 'The structure coloured by the least established semantic-coverage state among represented operations. Containers aggregate their descendant mappings; colour is not a score and no-content is not failure.'
      : 'The whole repository, collapsed. Open a container to see what is inside it; select a mapping to read its operations.'}
      {' '}Colours and counts describe represented objects in this snapshot; they are not a confidence score.</p>
    <Failure error={error} onReload={onReload} onExpired={onExpired} onRetry={() => {setError(null); load('').catch(() => {});}}/>
    <form className="live-search" onSubmit={runSearch}><label>{workflow ? 'Find a project, folder, package or load plan' : 'Find a project, folder or mapping'}
      <input value={query} maxLength={100} onChange={e => setQuery(e.target.value)}/></label><Button type="submit">Search</Button>
      {focus && <Button type="button" onClick={() => {setFocus(null); setFit(f => f + 1);}}>Show whole repository</Button>}
      <Button type="button" onClick={() => {setExpanded(new Set()); setFocus(null); setMessage(''); setFit(f => f + 1);}}>Collapse all</Button></form>
    {hits && <div className="live-operation-list" role="region" aria-label="Search results">
      {!hits.length && <p>Nothing matches.</p>}
      <ul className="live-list">{hits.map(h => <li key={h.id}><button className="button" onClick={() => reveal(h)}>
        <strong>{h.name || '(unnamed)'}</strong> <span className="small muted">{h.kind}</span></button></li>)}</ul></div>}
    {message && <p className="live-message" role="status">{message}</p>}
    {busy && <p className="small muted" role="status">Loading…</p>}
    {flowsOn && flows && <p className="small" role="status">{flows.stats.linked_mapping_pairs
      ? plural(flows.edges.length, 'link group') + ' drawn between visible items · ' + flows.inside + ' inside one container · ' + flows.outside + ' with an end not shown. In the whole snapshot ' + plural(flows.stats.linked_mapping_pairs, 'mapping pair') + ' share ' + plural(flows.stats.shared_datasets, 'dataset') + ' by exact reference; ' + flows.stats.name_only_edges + ' name-only and ' + flows.stats.opaque_edges + ' opaque edges are not drawn.'
      : 'No pair of mappings shares a dataset by exact reference in this snapshot, so no link is drawn (' + flows.stats.name_only_edges + ' name-only and ' + flows.stats.opaque_edges + ' opaque edges are not drawn). This describes what the stored references resolve to; it does not prove that no data flows.'}</p>}
    {qualityOn && <div className="atlas-heat-legend" role="list" aria-label="Quality heat legend">
      {SEGMENTS.map(s => <span role="listitem" key={s} className={'atlas-heat-key atlas-heat-' + s}>{STATUS[s]}</span>)}
      <span className="small muted">Worst represented semantic-coverage state; read the counts, not only colour.</span></div>}
    {flowDetail && <section className="atlas-selection" aria-label="Resolved links"><h2>Resolved links</h2>
      <p className="small muted">{(byId.current.get(flowDetail.edge.source) || {}).name} → {(byId.current.get(flowDetail.edge.target) || {}).name} · {plural(flowDetail.total, 'mapping pair')}</p>
      <ul className="live-list">{flowDetail.items.map((i, k) => <li key={k}><strong>{i.writer.name}</strong> writes, <strong>{i.reader.name}</strong> reads · {i.datasets.join(', ')}{i.dataset_count > i.datasets.length ? ' and ' + (i.dataset_count - i.datasets.length) + ' more' : ''}</li>)}</ul>
      {flowDetail.truncated && <p className="small muted">Only the first {flowDetail.items.length} pairs are listed.</p>}
      <div className="button-row"><Button onClick={() => setFlowDetail(null)}>Close</Button></div></section>}
    {focusItem && <p className="small">Focused on <strong>{focusItem.name}</strong>
      {tree[focus]?.path?.length ? ' · ' + tree[focus].path.map(p => p.name).join(' / ') : ''}. Double-click a container to focus it.</p>}
    {current && <section className="atlas-selection" aria-label="Selected item"><h2>{current.name || '(unnamed)'}</h2>
      <p className="small muted">{current.kind.replace(/_/g, ' ')} · {statusText(current)}</p><p>{meta(current)}</p>
      {current.statuses && <p className="small">{SEGMENTS.filter(s => current.statuses[s]).map(s => current.statuses[s] + ' ' + (STATUS[s] || s).toLowerCase()).join(' · ')}</p>}
      {current.kind === 'operation' && <AtlasOperationDetail key={current.id} item={current} snapshot={snapshot} onReload={onReload} onExpired={onExpired}/>}
      {current.relation_state && current.relation_state !== 'stored_parent_keys' &&
        <p className="live-message">Parent relation: {current.relation_state.replace(/_/g, ' ')}. Shown at the top level instead of a guessed parent.</p>}
      <div className="button-row">
        {current.expandable && <Button onClick={() => toggle(current)}>{expanded.has(current.id) ? 'Collapse' : 'Expand'}</Button>}
        {current.expandable && current.kind !== 'operation' && <Button onClick={() => focusOn(current)}>Focus on this</Button>}
        {(current.kind === 'step' ? !!current.invokes && current.invokes.startsWith('odi:mapping:')
          : (current.kind === 'mapping' || current.kind === 'operation') && current.status !== 'no_content') &&
          <Button primary onClick={() => open(current)}>Open in Mapping</Button>}</div></section>}
    {failed && <p role="alert" className="empty">Layout unavailable. Use the table view below.</p>}
    {!tree[''] && !error && <p role="status" className="empty">Loading the repository…</p>}
    {tree[''] && !tree[''].items.length && <p>No projects, folders or mappings were returned for this snapshot.</p>}
    <Ctx.Provider value={ctx}><div className="graph-inner atlas-canvas" aria-label="Repository atlas graph">
      <ReactFlow nodes={laid.nodes} edges={edges} nodeTypes={nodeTypes} minZoom={0.05} maxZoom={1.7} nodesDraggable={false}
        nodesConnectable={false} deleteKeyCode={null} zoomOnDoubleClick={false} onInit={f => {flow.current = f;}}
        onEdgeClick={(_, edge) => edge.data && edge.data.flow && openFlow(edge.data.flow)}>
        <Background gap={20} color="#d8e2e9"/><Controls showInteractive={false}/></ReactFlow></div>
    <details className="atlas-table"><summary>Table view</summary>
      {flowsOn && flows && flows.edges.length > 0 && <ul aria-label="Resolved links between visible items">{flows.edges.map(e =>
        <li key={e.id}><button className="button" onClick={() => openFlow(e)}>{(byId.current.get(e.source) || {}).name} → {(byId.current.get(e.target) || {}).name}</button>
          <span className="small muted"> {plural(e.links, 'link')} · {plural(e.datasets, 'dataset')}</span></li>)}</ul>}
      <ul role="tree" aria-label="Visible repository items">{vis.nodes.map(n => n.more
        ? <li role="none" key={n.id} style={{paddingLeft: n.depth * 18}}><Button onClick={() => more(n.parentKey)}>Load more ({n.shown} of {n.total})</Button></li>
        : <li role="treeitem" aria-level={n.depth + 1} aria-expanded={n.item.expandable ? n.expanded : undefined} key={n.item.id}
            style={{paddingLeft: n.depth * 18}}>
          {n.item.expandable && <Button aria-label={(n.expanded ? 'Collapse ' : 'Expand ') + n.item.name} onClick={() => toggle(n.item)}>{n.expanded ? '▾' : '▸'}</Button>}
          <button className="button" aria-pressed={selected === n.item.id} onClick={() => select(n.item)}>{n.item.name || '(unnamed)'}</button>
          <span className="small muted"> {n.item.kind.replace(/_/g, ' ')} · {meta(n.item)}</span> <span className={'chip chip-' + n.item.status}>{statusText(n.item)}</span></li>)}</ul></details></Ctx.Provider>
  </div>;
}

export function AtlasView(props) {
  const [lens, setLens] = useState('structure');
  return <section><h1>Atlas</h1>
    <div className="button-row atlas-lens" role="group" aria-label="Atlas lens">
      {[['structure', 'Structure'], ['quality', 'Quality heat'], ['dataflow', 'Dataflow'], ['workflow', 'Workflow']].map(([id, label]) =>
        <button key={id} className={'button' + (lens === id ? ' button-primary' : '')} aria-pressed={lens === id}
          onClick={() => setLens(id)}>{label}</button>)}</div>
    <AtlasLens key={lens} lens={lens} {...props}/></section>;
}
