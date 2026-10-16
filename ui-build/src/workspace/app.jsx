import React, {useEffect, useState, useCallback} from 'react';
import {createRoot} from 'react-dom/client';
import {createApiProvider, clientStats} from './provider.js';
import {MappingGraph} from './graph.jsx';
import {Button,useRead,Failure,Fields,TechnicalDetail} from './common.jsx';
import {Physical,LineageView,WorkflowView,ObjectBrowser,Profiles} from './views.jsx';
import {Overview,QualityView} from './extra-views.jsx';
import {AtlasView} from './atlas.jsx';
import {CheckPage, ReportProblem, runGuidedCheck, reportCheck, installClientErrorCapture} from './check.jsx';
import '../demo/style.css';
import './style.css';

const api = createApiProvider();
function Quality({quality}) {
  return <section><h3>Quality dimensions</h3><dl className="live-dl">
    {Object.entries(quality?.states || {}).map(([dimension,state]) => <React.Fragment key={dimension}>
      <dt>{dimension}</dt><dd>{state}</dd></React.Fragment>)}
    {!Object.keys(quality?.states || {}).length && <><dt>All dimensions</dt><dd>unknown</dd></>}
    <dt>Validation</dt><dd>{quality?.validation || 'pending'}</dd>
  </dl><h3>Reasons</h3><ul>{(quality?.reasons || []).map(r => <li key={r}>{r}</li>)}</ul>
    <p className="small muted">Omitted dimensions are unknown, not verified.</p>
    {!quality?.reasons?.length && <p className="muted">No reason codes supplied. This is not a claim of completeness.</p>}</section>;
}
function Tree({node, depth = 0}) {
  if (!node) return <p>No structured tree available.</p>;
  if (depth >= 64) return <p>Tree display depth limit reached.</p>;
  return <li><strong>{node.kind}</strong> {node.value ?? ''}
    {node.binding && <code> → {node.binding}</code>}{node.raw && <pre>{node.raw}</pre>}
    {node.children?.length > 0 && <ol>{node.children.map((n,i) => <Tree key={i} node={n} depth={depth+1}/>)}</ol>}</li>;
}
function Evidence({data}) {
  return <section><h3>Provenance · local only</h3><p>Origin: {data.origin}</p>
    {data.evidence ? <><p>Rule: {data.evidence.rule_id} · version {data.evidence.rule_version}</p>
      <ul>{data.evidence.inputs.map((ref,i) => <li key={i}><code>{ref.table} / {ref.key}{ref.field ? ' / '+ref.field : ''}</code></li>)}</ul></>
      : <p>No evidence supplied. Do not infer provenance from the label.</p>}</section>;
}
function Expression({snapshot,id,onReload,onExpired}) {
  const [retry,setRetry] = useState(0);
  const state = useRead(snapshot+id+retry, signal => Promise.all([
    api.expression(snapshot,id,signal),api.evidence(snapshot,id,signal)]));
  return <section className="live-expression">
    {state.pending && <p role="status">Loading expression…</p>}
    <Failure error={state.error} onReload={onReload} onExpired={onExpired} onRetry={() => setRetry(retry+1)}/>
    {state.data && <><h3>Expression {id}</h3><p>Text state: {state.data[0].expression.raw_state}</p>
      <pre aria-label="Original expression">{state.data[0].expression.raw ?? '(text missing)'}</pre>
      <p>Dialect: {state.data[0].expression.dialect || 'unknown'}</p>
      <p>Owner: {state.data[0].expression.owner}</p>
      <h3>Ordered expression tree</h3><ol className="live-tree">{state.data[0].expression.tree
        ? <Tree node={state.data[0].expression.tree}/> : <li>No structured tree available.</li>}</ol>
      <Quality quality={state.data[0].expression.quality}/><Evidence data={state.data[1]}/></>}
  </section>;
}
const INSPECTOR = {min: 260, max: 720, step: 24, fallback: 320};
function savedWidth() {
  try { const v = Number(localStorage.getItem('odiapi.inspectorWidth')); return v >= INSPECTOR.min && v <= INSPECTOR.max ? v : INSPECTOR.fallback; }
  catch { return INSPECTOR.fallback; }
}
/** Keyboard and pointer resizing of the inspector; the width is a per-browser convenience only. */
function InspectorResizer({width,setWidth}) {
  const clamp = w => Math.max(INSPECTOR.min, Math.min(INSPECTOR.max, Math.round(w)));
  const update = w => {const v = clamp(w); setWidth(v); try {localStorage.setItem('odiapi.inspectorWidth', String(v));} catch {/* storage unavailable */}};
  const drag = event => {
    event.preventDefault();
    const startX = event.clientX, start = width;
    const move = e => update(start + (startX - e.clientX));
    const up = () => {window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up);};
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
  };
  return <div className="inspector-resizer" role="separator" aria-orientation="vertical" aria-label="Resize inspector" tabIndex={0}
    aria-valuemin={INSPECTOR.min} aria-valuemax={INSPECTOR.max} aria-valuenow={width} onPointerDown={drag}
    onKeyDown={e => {if (e.key==='ArrowLeft') {e.preventDefault();update(width+INSPECTOR.step);}
      if (e.key==='ArrowRight') {e.preventDefault();update(width-INSPECTOR.step);}
      if (e.key==='Home') {e.preventDefault();update(INSPECTOR.fallback);}}}/>;
}
function Inspector({snapshot,id,onReload,onExpired,resizer}) {
  const [tab,setTab] = useState('Fields'), [retry,setRetry] = useState(0), [expression,setExpression] = useState('');
  const state = useRead(id ? snapshot+id+retry : '', signal => Promise.all([
    api.operation(snapshot,id,signal),api.evidence(snapshot,id,signal)]));
  useEffect(() => {setExpression('');}, [id,snapshot]);
  const detail = state.data?.[0], op = detail?.operation;
  const expressions = op ? [...new Set([...op.field_expressions,...op.predicates,...op.grouping,...op.ordering])] : [];
  const expressionId = expressions.includes(expression) ? expression : expressions[0];
  return <aside className="inspector" aria-label="Operation inspector">{resizer}
    <div className="inspector-top"><div className="inspector-heading"><div className="node-kind">Operation inspector</div>
      <h2>{detail?.label || 'Select an operation'}</h2></div></div>
    <div className="inspector-tabs" role="tablist" aria-label="Inspector sections">
      {['Fields','Expression','Evidence','Quality','Physical'].map(t => <button key={t} role="tab" aria-selected={tab===t} onClick={() => setTab(t)}>{t}</button>)}
    </div><div className="inspector-content" role="tabpanel">
      {state.pending && <p role="status">Loading operation…</p>}
      <Failure error={state.error} onReload={onReload} onExpired={onExpired} onRetry={() => setRetry(retry+1)}/>
      {!id && <p>Choose an operation in the graph or list. Source-only components have no inferred operation.</p>}
      {op && <><p className="small muted">{op.kind} · {op.origin}</p><code className="live-id">{op.id}</code>
        {tab==='Fields' && <><h3>Connection ports</h3>{op.ports.length ? <ul>{op.ports.map((p,i) => <li key={i}>{p.name} · {p.direction} · position {p.position}</li>)}</ul>
          : <p>No ports supplied. Ports are not a complete column inventory.</p>}
          <h3>Operation</h3><p>Write intent: {op.write_intent || 'not declared'}</p>
          <p>Inputs: {op.inputs.map(i => detail.labels?.[i] || i).join(', ') || 'none supplied'}</p>
          <p>Outputs: {op.outputs.map(i => detail.labels?.[i] || i).join(', ') || 'none supplied'}</p>
          <h3>Parameters</h3>{op.parameters.length ? <dl className="live-dl">{op.parameters.map(([k,v],i) => <React.Fragment key={i}><dt>{k}</dt><dd>{v===null||v===''?'not stored':String(v)}</dd></React.Fragment>)}</dl> : <p className="muted">No parameters stored.</p>}
          <h3>Not interpreted</h3><ul>{op.unsupported.map(u => <li key={u}>{u}</li>)}</ul>
          <TechnicalDetail value={detail}/></>}
        {tab==='Expression' && (expressions.length ? <><label>Expression<select value={expressionId} onChange={e => setExpression(e.target.value)}>
          {expressions.map(e => <option key={e}>{e}</option>)}</select></label>
          <Expression key={expressionId} snapshot={snapshot} id={expressionId} onReload={onReload} onExpired={onExpired}/></>
          : <p>No expression IDs supplied for this operation. This does not prove that it has no transformation.</p>)}
        {tab==='Evidence' && <Evidence data={state.data[1]}/>}{tab==='Quality' && <Quality quality={op.quality}/>}</>}
      {op && tab==='Physical' && (detail.datastore_id != null
        ? <Physical snapshot={snapshot} tableId={detail.datastore_id} actions={{onReload,onExpired}}/>
        : <p>No resolved datastore for this operation. A physical binding cannot be inferred.</p>)}
    </div></aside>;
}
/** Table alternative to the native graph: one row per stored field, components without rows stay visible. */
function FieldTable({graph,types,fields,truncated,onSelect}) {
  return <div className="live-table-wrap"><table className="live-table" aria-label="Native components and stored fields">
    <thead><tr><th>Component</th><th>Type</th><th>Port</th><th>Field</th><th>Stored type</th><th>Position</th></tr></thead>
    <tbody>{graph.nodes.flatMap(n => (fields[n.id]?.length ? fields[n.id] : [null]).map((f,i) => <tr key={n.id+':'+i}>
      <td>{i===0 ? <button className="link-button" onClick={() => onSelect(n.id)}>{n.label || n.id}</button> : ''}</td><td>{i===0 ? types[n.id] : ''}</td>
      {f ? <><td>{f.port} · {f.direction}</td><td>{f.name}</td><td>{f.type || 'not stored'}</td><td>{f.position ?? ''}</td></>
        : <td colSpan={4} className="muted">No stored fields</td>}</tr>))}</tbody></table>
    {Object.keys(truncated).length>0 && <p role="status">Some components have more fields than the API limit; the remainder is not shown.</p>}</div>;
}
function Mapping({snapshot,mapping,onReload,onExpired}) {
  const [view,setView] = useState('ODI native'), [selected,setSelected] = useState([]), [sourceSelection,setSourceSelection] = useState('');
  const [showFields,setShowFields] = useState(false), [tableView,setTableView] = useState(false), [width,setWidth] = useState(savedWidth);
  const [retry,setRetry] = useState(0);
  const state = useRead(snapshot+':'+mapping.id+':'+retry, signal => Promise.all([
    api.graph(snapshot,mapping.id,signal),api.source(snapshot,mapping.id,signal)]));
  useEffect(() => {setSelected([]);setSourceSelection('');},[snapshot,mapping.id]);
  const graphs = state.data;
  const semantic = graphs?.[0], native = graphs?.[1];
  const links = native?.origin_links || [];
  const types = Object.fromEntries((native?.components || []).map(c => [c.id,c.type]));
  const nativeIds = [...new Set([sourceSelection,...links.filter(l => selected.includes(l.operation_id)).map(l => l.source_id)])];
  const selectSource = id => {setSourceSelection(id);setSelected([...new Set(links.filter(l => l.source_id===id).map(l => l.operation_id))]);};
  const selectOperation = id => {setSourceSelection('');setSelected([id]);};
  const actions = {onReload,onExpired};
  return <><div className="live-mapping-title"><h1>{mapping.name || '(unnamed mapping)'}</h1><span className="muted">Mapping {mapping.id}</span></div>
    <div className="live-layout" style={{gridTemplateColumns:`minmax(0,1fr) ${width}px`}}><section className="live-canvas-panel">
      <div className="live-toolbar"><div className="segmented" aria-label="Representation">
        {['ODI native','Standard model','Compare'].map(v => <button key={v} aria-pressed={view===v} onClick={() => setView(v)}>{v}</button>)}
      </div>{view!=='Standard model' && <><Button aria-pressed={showFields} onClick={() => setShowFields(!showFields)}>{showFields ? 'Hide fields' : 'Show fields'}</Button>
        <Button aria-pressed={tableView} onClick={() => setTableView(!tableView)}>{tableView ? 'Graph view' : 'Table view'}</Button></>}
      <span className="small muted">Snapshot-bound · Read only</span></div>
      {state.pending && <p className="empty" role="status">Loading mapping…</p>}
      <Failure error={state.error} {...actions} onRetry={() => setRetry(retry+1)}/>
      {graphs && <>
        {[semantic,native.graph].some(g => g.truncated) && <div role="status" className="live-message">Partial graph: some nodes or edges are hidden by API limits. Counts below apply only to returned endpoints.
          <p>Semantic: {semantic.hidden_nodes} hidden nodes, {semantic.hidden_edges} hidden edges. Native: {native.graph.hidden_nodes} hidden nodes, {native.graph.hidden_edges} hidden edges.</p></div>}
        {native.fields_availability==='not_collected' && <p className="small muted">Stored fields were not collected for this snapshot; nodes show ports only.</p>}
        {tableView && view!=='Standard model' ? <FieldTable graph={native.graph} types={types} fields={native.fields||{}} truncated={native.fields_truncated||{}} onSelect={selectSource}/> :
        <div className={'graph-canvas '+(view==='Compare' ? 'compare' : '')}>
          {view!=='Standard model' && <>{view==='Compare' && <div className="compare-label">ODI native · observed components and connections</div>}
            <MappingGraph graph={native.graph} types={types} selected={nativeIds} onSelect={selectSource} fields={native.fields} showFields={showFields}/></>}
          {view!=='ODI native' && <>{view==='Compare' && <div className="compare-label">Standard model · derived, bounded semantics</div>}
            <MappingGraph graph={semantic} selected={selected} onSelect={selectOperation}/></>}
        </div>}
        <div className="live-operation-list"><h3>Operations · accessible graph alternative</h3>
          {!semantic.nodes.length && <p>No operations returned.</p>}
          {semantic.nodes.map(n => <button className="button" key={n.id} aria-pressed={selected.includes(n.id)} onClick={() => selectOperation(n.id)}>{n.label || n.id}</button>)}
          <h3>Native components</h3>{native.graph.nodes.map(n => <button className="button" key={n.id} aria-pressed={nativeIds.includes(n.id)} onClick={() => selectSource(n.id)}>{n.label || n.id} · {types[n.id]}</button>)}
          {sourceSelection && !selected.length && <p role="status">No evidence-linked operation for this component.</p>}
          {selected.length>1 && <label>Linked operations<select value={selected[0]} onChange={e => setSelected([e.target.value,...selected.filter(id => id!==e.target.value)])}>
            {selected.map(id => <option key={id} value={id}>{semantic.nodes.find(n => n.id===id)?.label || id}</option>)}</select></label>}
        </div><Profiles snapshot={snapshot} mapping={mapping.id} actions={actions}/></>}
    </section><Inspector key={snapshot+mapping.id} snapshot={snapshot} id={graphs ? selected[0] : null} {...actions}
      resizer={<InspectorResizer width={width} setWidth={setWidth}/>}/></div></>;
}
function MappingBrowser({snapshot,onReload,onExpired,initial}) {
  const [draft,setDraft] = useState(''), [query,setQuery] = useState(''), [cursor,setCursor] = useState('');
  const [mapping,setMapping] = useState(initial || null), [retry,setRetry] = useState(0);
  const state = useRead(JSON.stringify([snapshot,query,cursor,retry]), signal => api.mappings(snapshot,query,cursor,signal));
  return <><form className="live-search" onSubmit={e => {e.preventDefault();setQuery(draft);setCursor('');setMapping(null);}}>
    <label>Find a mapping<input maxLength={200} value={draft} onChange={e => setDraft(e.target.value)} placeholder="Search mapping names"/></label>
    <Button type="submit">Search</Button><Button type="button" onClick={() => {setDraft('');setQuery('');setCursor('');setMapping(null);setRetry(retry+1);}}>Reset</Button>
  </form>
    {state.pending && <p role="status">Loading mappings…</p>}
    <Failure error={state.error} onReload={onReload} onExpired={onExpired} onRetry={() => setRetry(retry+1)}/>
    {state.data && <div className="live-results"><p className="small muted">{state.data.total} matching mappings · {state.data.items.length} on this page</p>
      {!state.data.items.length && <p>No mappings match this search. Reset to see available mappings.</p>}
      <label>Mapping<select aria-label="Mapping" value={mapping?.id ?? ''} onChange={e => setMapping(state.data.items.find(m => String(m.id)===e.target.value) || null)}>
        <option value="">Select a mapping</option>{state.data.items.map(m => <option key={m.id} value={m.id}>{m.name || '(unnamed)'} · {m.operations} operations</option>)}
      </select></label>
      {cursor && <Button onClick={() => {setCursor('');setMapping(null);}}>First page</Button>}
      {state.data.next_cursor && <Button onClick={() => {setCursor(state.data.next_cursor);setMapping(null);}}>Next page</Button>}
    </div>}
    {mapping && <Mapping key={snapshot+mapping.id} mapping={mapping} snapshot={snapshot} onReload={onReload} onExpired={onExpired}/>}
  </>;
}
const tourLink = step => '/workspace/tour/?tour=product&step=' + step;
const GUIDES = {
  Overview: {text: ['Start with a mapping, or open a review item to read what the snapshot could not establish.',
    'Counts describe represented objects in this snapshot only; they are not a confidence score.'], steps: [['T01','Product overview'],['T15','Understand snapshot scope']]},
  Atlas: {text: ['The whole repository as collapsed containers. Click the arrow to open a project, folder or mapping; double-click or use Focus to isolate a branch.',
    'Colour bars and counts inventory the represented mappings below each container. A mapping without components is shown as no content, not as complete.'],
    steps: [['T01','Product overview'],['T02','Find an object']]},
  Mapping: {text: ['ODI native shows stored components and connections; Standard model shows the derived operations. Compare links them only through recorded evidence.',
    'Show fields lists stored fields inside native nodes; Table view lists every field. Select an operation to read its expression, evidence, quality and physical binding.'],
    steps: [['T03','Native representation'],['T05','Canonical semantics'],['T06','Compare representations'],['T07','Inspect an expression'],['T08','Follow calculation order']]},
  Explorer: {text: ['Projects and folders follow stored parent keys only. Orphaned or cyclic branches appear at the root with a warning.'], steps: [['T02','Find an object']]},
  Lineage: {text: ['Dataset and column dependencies come from the selected snapshot. Downstream means possible impact within the chosen hops, not execution history.',
    'Name-only datasets are unresolved references, kept separate per mapping.'], steps: [['T09','Explore lineage'],['T10','Review possible impact']]},
  Workflows: {text: ['Success and failure links are configured transitions, including cycles. They are not execution results.'], steps: [['T12','Read workflow structure']]},
  Artifacts: {text: ['Metadata of registered objects. For code bodies only the stored state and length are read; text is never fetched.'], steps: [['T13','Browse artifacts']]},
  Quality: {text: ['Each quality dimension is read separately, per mapping and per operation. Unknown never becomes complete, and nothing here is production validation.'], steps: [['T14','Review quality evidence']]},
  Check: {text: ['Runs a fixed, read-only set of steps on this repository and records how long each took. Only numbers and fixed words are saved, on this host.',
    'The result joins the next return file. It does not replace comparing screens with ODI Studio.'], steps: [['T01','Product overview']]},
};
function PageGuide({page,onClose}) {
  const g = GUIDES[page];
  return <aside className="live-guide" aria-label="Page guide"><div className="section-header"><h2>{page} · guide</h2><Button onClick={onClose}>Close guide</Button></div>
    {g.text.map((t,i) => <p key={i}>{t}</p>)}
    <h3>Related tour steps · invented data</h3><ul>{g.steps.map(([id,title]) => <li key={id}><a href={tourLink(id)}>{id} · {title}</a></li>)}</ul></aside>;
}
function Workspace({user,onExpired,onLogout}) {
  const [startMapping,setStartMapping] = useState(null);
  const [revision,setRevision] = useState(0), [page,setPage] = useState('Mapping'), [guide,setGuide] = useState(false);
  const [check,setCheck] = useState({phase:'idle',steps:[],saved:null,completed:false}), [report,setReport] = useState(false);
  const stopRef = React.useRef(false);
  const state = useRead('snapshot:'+revision, signal => api.snapshot(signal));
  const reload = () => setRevision(revision+1);
  const openMapping = m => {setStartMapping({id:m.id,name:m.name,operations:m.operations});setPage('Mapping');};
  async function startCheck() {
    if (!state.data) return;
    stopRef.current = false; setCheck({phase:'running',steps:[],saved:null,completed:false});
    const outcome = await runGuidedCheck({snapshot: state.data.info.snapshot_id, go: p => {setStartMapping(null);setPage(p);}, openMapping,
      onStep: s => setCheck(c => ({...c, steps: [...c.steps, s]})), shouldStop: () => stopRef.current});
    setPage('Check');
    let saved = false;
    try {await reportCheck(outcome); saved = true;} catch {saved = false;}
    setCheck({phase:'done', steps: outcome.steps, saved, completed: outcome.completed});
  }
  return <div className="app-shell live-shell"><aside className="sidebar">
    <div className="live-brand">odiapi</div><div className="workspace-label">Repository workspace</div>
    <nav aria-label="Main navigation">{['Overview','Atlas','Mapping','Explorer','Lineage','Workflows','Artifacts','Quality','Check'].map(n =>
      <button key={n} className={page===n?'active':''} onClick={()=>setPage(n)}>{n}</button>)}
    </nav>
    <div className="sidebar-bottom"><a className="button" href="/workspace/tour/">Product tour</a><a className="button" href="/">Previous interface</a><p className="small">Training always uses invented data. Progress is saved to your account.</p></div>
  </aside><div className="main-shell"><header className="topbar"><div className="topbar-path">Repository / {page}</div><div className="topbar-actions">
    <span className="demo-badge">Connected API · Integration preview</span><Button aria-pressed={report} onClick={() => setReport(!report)}>Report a problem</Button><Button aria-pressed={guide} onClick={() => setGuide(!guide)}>Page guide</Button><span>{user}</span><Button onClick={onLogout}>Sign out</Button></div></header>
    <div className="preview-strip">Read-only workspace. Protected content stays on this host. No external services or model calls.</div>
    <main>{check.phase==='running' && <div className="live-message" role="status">Guided check running: step {check.steps.length+1} of 15. The page changes while it runs. <Button onClick={() => {stopRef.current = true;}}>Stop</Button></div>}
      {report && <ReportProblem page={page} onClose={() => setReport(false)}/>}{guide && <PageGuide page={page} onClose={() => setGuide(false)}/>}{state.pending && <p role="status">Loading current snapshot…</p>}
      <Failure error={state.error} onExpired={onExpired} onReload={reload} onRetry={reload}/>
      {state.data && <><section className="live-snapshot" aria-label="Snapshot information"><div><span className="small muted">Snapshot</span>
        <code>{state.data.info.snapshot_id}</code><p className="small">{state.data.info.acquired_to} · {state.data.info.consistency}</p></div>
        <Button onClick={reload}>Reload current snapshot</Button></section>
        {state.data.last_refresh_error && <p role="status" className="live-message">The last refresh failed. Showing the last published snapshot; it may be outdated.</p>}
        {page==='Mapping' && <MappingBrowser key={state.data.info.snapshot_id+revision+(startMapping?startMapping.id:'')} initial={startMapping} snapshot={state.data.info.snapshot_id} onReload={reload} onExpired={onExpired}/>}
        {page==='Overview' && <Overview data={state.data} onNavigate={p=>{setStartMapping(null);setPage(p);}} onOpenMapping={m=>{setStartMapping({id:m.id,name:m.name,operations:m.operations});setPage('Mapping');}} actions={{onReload:reload,onExpired}}/>}
        {page==='Atlas' && <AtlasView key={state.data.info.snapshot_id+revision} snapshot={state.data.info.snapshot_id} onReload={reload} onExpired={onExpired} onOpenMapping={m=>{setStartMapping({id:m.id,name:m.name,operations:m.operations});setPage('Mapping');}}/>}
        {page==='Check' && <CheckPage state={check} onStart={startCheck} onStop={() => {stopRef.current = true;}}/>}
        {page==='Quality' && <QualityView key={state.data.info.snapshot_id+revision} snapshot={state.data.info.snapshot_id} actions={{onReload:reload,onExpired}}
          onOpenMapping={m=>{setStartMapping({id:m.id,name:m.name,operations:m.operations});setPage('Mapping');}}/>}
        {page==='Lineage' && <LineageView key={state.data.info.snapshot_id+revision} snapshot={state.data.info.snapshot_id} actions={{onReload:reload,onExpired}}/>}
        {page==='Workflows' && <WorkflowView key={state.data.info.snapshot_id+revision} snapshot={state.data.info.snapshot_id} actions={{onReload:reload,onExpired}}/>}
        {['Explorer','Artifacts'].includes(page) && <ObjectBrowser key={page+state.data.info.snapshot_id+revision} snapshot={state.data.info.snapshot_id} artifacts={page==='Artifacts'} actions={{onReload:reload,onExpired}}/>}</>}
    </main></div></div>;
}
function App() {
  const [user,setUser] = useState(null), [pending,setPending] = useState(true), [error,setError] = useState('');
  const [username,setUsername] = useState(''), [password,setPassword] = useState('');
  const expired = useCallback(() => {setUser(null);setPassword('');setError('Your session ended. Sign in again.');},[]);
  useEffect(() => {const c = new AbortController();api.session(c.signal).then(s => setUser(s.user)).catch(e => {
    if (e.status!==401 && e.name!=='AbortError') setError(e.message);
  }).finally(() => {if (!c.signal.aborted) setPending(false);});return () => c.abort();},[]);
  async function login(event) {
    event.preventDefault();setPending(true);setError('');
    try {const session=await api.login(username,password);setUser(session.user);setPassword('');}
    catch(e) {setPassword('');setError(e.status===401 ? 'Sign-in failed. Check your credentials or try again later.' : e.message);}
    finally {setPending(false);}
  }
  async function logout() {
    try {await api.logout();setUser(null);setPassword('');setError('');}
    catch(e) {if(e.status===401) expired();else setError(e.message);}
  }
  if (user) return <>{error && <div className="live-message" role="alert">{error}</div>}<Workspace user={user} onExpired={expired} onLogout={logout}/></>;
  return <div className="live-login"><form onSubmit={login}><div className="live-brand">odiapi</div><h1>Repository workspace</h1>
    <p className="muted">Sign in to inspect mappings and their evidence. No sample fallback is used.</p>
    <label>Username<input autoComplete="username" required value={username} onChange={e => setUsername(e.target.value)}/></label>
    <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)}/></label>
    {error && <p role="alert">{error}</p>}<Button primary disabled={pending}>{pending ? 'Connecting…' : 'Sign in'}</Button>
  </form></div>;
}
installClientErrorCapture(clientStats);
createRoot(document.getElementById('root')).render(<App/>);
