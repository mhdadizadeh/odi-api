import React,{useState} from 'react';
import {createApiProvider} from './provider.js';
import {Button,useRead,ReadState,Readable,Fields,TechnicalDetail} from './common.jsx';
import {MappingGraph} from './graph.jsx';
import {Hierarchy} from './extra-views.jsx';
const api=createApiProvider();
const key=(...parts)=>JSON.stringify(parts);
function Data({value,title}) {return <Readable value={value} title={title}/>;}
function Truncation({graph}) {return graph.truncated && <p className="live-message" role="status">
  Partial graph: {graph.hidden_nodes} known omitted nodes, {graph.hidden_edges} known omitted edges.
  Traversal may have stopped at an API limit; these are not full-repository totals.</p>;}
function Pages({data,cursor,setCursor}) {return <div className="button-row">
  {cursor&&<Button onClick={()=>setCursor('')}>First page</Button>}
  {data.next_cursor&&<Button onClick={()=>setCursor(data.next_cursor)}>Next page</Button>}</div>;}

export function Profiles({snapshot,mapping,actions}) {
  const [standard,setStandard]=useState(''),[retry,setRetry]=useState(0);
  const state=useRead(standard?key(snapshot,mapping,standard,retry):'',s=>api.profile(snapshot,standard,mapping,s));
  function download() {
    const url=URL.createObjectURL(new Blob([JSON.stringify(state.data,null,2)],{type:'application/json'}));
    const a=document.createElement('a');a.href=url;a.download='odiapi-'+standard+'-local-only.json';a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <section className="live-operation-list live-profile"><h3>Bounded standard profiles · local only</h3>
    <p>These exports contain repository semantics. Keep them on production; never put them in the return bundle.</p>
    <label>Profile<select value={standard} onChange={e=>setStandard(e.target.value)}><option value="">Choose a profile to inspect</option>
      <option value="substrait">Substrait · selected mapping expression subset</option><option value="openlineage">OpenLineage · whole snapshot, declared default context</option></select></label>
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><p>Profile losses and unsupported items below are part of the result, not silently translated.</p>
      {state.data.truncated&&<p role="status" className="live-message">Export is truncated to the API limit.</p>}
      <pre className="live-data">{JSON.stringify(state.data,null,2)}</pre><Button onClick={download}>Download locally · do not transfer</Button></>}
  </section>;
}

export function Physical({snapshot,tableId,actions}) {
  const [context,setContext]=useState(''),[retry,setRetry]=useState(0);
  const contexts=useRead(key(snapshot,'contexts',retry),signal=>api.contexts(snapshot,signal));
  const binding=useRead(contexts.data?key(snapshot,tableId,context,retry):'',signal=>Promise.all([
    api.physical(snapshot,tableId,context,signal),api.merges(snapshot,context,signal)]));
  return <section><h3>Configured physical binding</h3><p>Configuration is not proof of where a job actually ran.</p>
    <ReadState state={contexts} actions={actions} retry={()=>setRetry(retry+1)}/>
    {contexts.data&&<label>Context<select value={context} onChange={e=>setContext(e.target.value)}>
      <option value="">Use declared API default</option>{contexts.data.items.map(c=><option key={c.id} value={c.code}>{c.code} — {c.name}</option>)}
    </select></label>}
    <ReadState state={binding} actions={actions} retry={()=>setRetry(retry+1)}/>
    {binding.data&&<><p>Context: {binding.data[0].context||'unresolved'} · source: {binding.data[0].context_source}</p>
      <Data value={binding.data[0].binding}/><h3>Context-wide physical merges</h3><Data value={binding.data[1].counts}/>
      <p className="muted small">Multiple logical objects sharing one physical binding do not become the same logical object.</p>
      <Data value={binding.data[1].merges}/>{binding.data[1].truncated&&<p role="status">Merge list is truncated.</p>}</>}
  </section>;
}

function ColumnPicker({snapshot,table,actions,onSelect,selected}) {
  const [cursor,setCursor]=useState(''),[retry,setRetry]=useState(0);
  const state=useRead(key(snapshot,table,cursor,retry),s=>api.columns(snapshot,table,cursor,s));
  return <section className="live-operation-list"><h3>Columns and dataset conditions</h3>
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><p>{state.data.total} registered columns · resolution: {state.data.resolved?'resolved':'unresolved'}</p>
      {!state.data.items.length&&<p>No registered columns returned for this dataset.</p>}
      {state.data.items.map(c=><Button key={c.key} aria-pressed={selected===c.key} onClick={()=>onSelect(c.key)}>{c.name} · {c.completeness||'unknown'}</Button>)}
      <Pages data={state.data} cursor={cursor} setCursor={setCursor}/>
      <details><summary>Indirect conditions · not column-value flows</summary><Data value={state.data.conditions}/></details>
      {state.data.conditions_truncated&&<p role="status">Condition evidence is truncated.</p>}</>}
  </section>;
}

function DependencyGraph({snapshot,root,column,direction,depth,actions}) {
  const [retry,setRetry]=useState(0),[selected,setSelected]=useState(root);
  const state=useRead(key(snapshot,root,column,direction,depth,retry),s=>api.lineage(snapshot,root,direction,depth,column,s));
  return <section className="live-canvas-panel">
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><Truncation graph={state.data.graph}/><div className="graph-canvas">
      <MappingGraph graph={state.data.graph} selected={[selected]} onSelect={setSelected}/></div>
      <div className="live-operation-list"><h3>{column?'Column':'Dataset'} dependencies · list alternative</h3>
        {state.data.graph.nodes.map(n=><Button key={n.id} aria-pressed={selected===n.id} onClick={()=>setSelected(n.id)}>{n.label}</Button>)}
        <p className="small muted">Possible dependencies within {depth} hops, not execution history or a guarantee of impact completeness.</p>
        <h3>Selected object</h3><Data value={state.data.items.find(n=>n.key===selected)||null}/>
        {column&&<p>Completeness: {state.data.completeness[selected]||'unknown'}</p>}
        <h3>Flows · rules and interpretation</h3><Data value={state.data.flows}/>
      </div></>}
  </section>;
}
/** Internal keys of unresolved references look like ?<mapping>.<component>.<name>; show the name and the scope. */
function datasetLabel(t) {
  if (t.resolved) return t.key;
  const m = /^\?(\d+)\.(\d+)\.(.+)$/.exec(t.key);
  return m ? m[3] + ' · name only (mapping ' + m[1] + ')' : t.key + ' · name only';
}

export function LineageView({snapshot,actions}) {
  const [draft,setDraft]=useState(''),[query,setQuery]=useState(''),[cursor,setCursor]=useState('');
  const [table,setTable]=useState(''),[column,setColumn]=useState(''),[direction,setDirection]=useState('both');
  const [depth,setDepth]=useState(3),[retry,setRetry]=useState(0);
  const state=useRead(key(snapshot,query,cursor,retry),s=>api.tables(snapshot,query,cursor,s));
  return <section><h1>Lineage & possible impact</h1><p className="muted">Dataset and column dependencies from the selected snapshot. No jobs are executed.</p>
    <form className="live-search" onSubmit={e=>{e.preventDefault();setQuery(draft);setCursor('');setTable('');setColumn('');}}>
      <label>Find a dataset<input maxLength={200} value={draft} onChange={e=>setDraft(e.target.value)}/></label><Button>Search datasets</Button>
      <Button type="button" onClick={()=>{setDraft('');setQuery('');setCursor('');setTable('');setColumn('');setRetry(retry+1);}}>Reset datasets</Button></form>
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<div className="live-results"><p>{state.data.total} matching datasets</p>
      <label>Dataset<select value={table} onChange={e=>{setTable(e.target.value);setColumn('');}}><option value="">Select a dataset</option>
        {state.data.items.map(t=><option key={t.key} value={t.key}>{datasetLabel(t)}</option>)}</select></label>
      <Pages data={state.data} cursor={cursor} setCursor={c=>{setCursor(c);setTable('');setColumn('');}}/>
    </div>}
    {table&&<><div className="live-toolbar"><label>Direction<select value={direction} onChange={e=>setDirection(e.target.value)}>
      <option value="both">Both directions</option><option value="upstream">Upstream</option><option value="downstream">Downstream · possible impact</option></select></label>
      <label>Depth<select value={depth} onChange={e=>setDepth(Number(e.target.value))}>{[1,2,3,5,10].map(n=><option key={n}>{n}</option>)}</select></label>
      {column&&<Button onClick={()=>setColumn('')}>Back to dataset graph</Button>}</div>
      <DependencyGraph key={key(table,column,direction,depth)} snapshot={snapshot} root={column||table} column={!!column} direction={direction} depth={depth} actions={actions}/>
      <ColumnPicker key={table} snapshot={snapshot} table={table} selected={column} onSelect={setColumn} actions={actions}/></>}
  </section>;
}

function Package({snapshot,id,actions}) {
  const [selected,setSelected]=useState(''),[retry,setRetry]=useState(0);
  const state=useRead(key(snapshot,id,retry),s=>api.workflow(snapshot,id,s));
  return <section className="live-canvas-panel"><ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><Truncation graph={state.data.graph}/><div className="graph-canvas"><MappingGraph graph={state.data.graph} selected={[selected]} onSelect={setSelected}/></div>
      <div className="live-operation-list"><h3>Package steps · control flow, not data lineage</h3>
        {state.data.graph.nodes.map(n=><Button key={n.id} aria-pressed={selected===n.id} onClick={()=>setSelected(n.id)}>{n.label} · {n.id}</Button>)}
        {!state.data.steps.length&&<p>No steps returned.</p>}
        {selected&&<><h3>Step, retry settings and provenance</h3><p>Success/failure links are configured transitions. They are not execution results.</p>
          <Data value={state.data.steps.find(s=>s.id===selected)||null}/></>}
      </div></>}
  </section>;
}
export function WorkflowView({snapshot,actions}) {
  const [id,setId]=useState(''),[retry,setRetry]=useState(0);
  const state=useRead(key(snapshot,'packages',retry),s=>Promise.all([api.packages(snapshot,s),api.inventory(snapshot,s)]));
  return <section><h1>Workflows</h1><p className="muted">Registered packages and configured success/failure paths, including cycles.</p>
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><div className="live-results"><label>Package<select value={id} onChange={e=>setId(e.target.value)}><option value="">Select a package</option>
      {state.data[0].items.map(p=><option key={p.id} value={p.id}>{p.name} · {p.steps} steps</option>)}</select></label>
      <p>{state.data[0].total} packages{state.data[0].truncated?' · list truncated':''}</p>
      {!state.data[0].total&&<p>No packages represented. Check capability availability below before interpreting this as absence.</p>}</div>
      {id&&<Package key={id} snapshot={snapshot} id={Number(id)} actions={actions}/>}
      <details className="live-operation-list"><summary>Inventory and unavailable capabilities</summary><Data value={state.data[1]}/></details>
    </>}
  </section>;
}

const allKinds=['project','folder','package','variable','function','function_impl','procedure','scenario','load_plan','load_plan_step'];
function LoadPlan({snapshot,id,actions}) {
  const [retry,setRetry]=useState(0),[selected,setSelected]=useState('');
  const state=useRead(key(snapshot,'load-plan',id,retry),s=>api.loadPlan(snapshot,id,s));
  return <section className="live-canvas-panel"><ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><h3 className="live-operation-list">Load plan containment · not execution order</h3><Truncation graph={state.data.graph}/>
      <div className="graph-canvas"><MappingGraph graph={state.data.graph} selected={[selected]} onSelect={setSelected}/></div>
      <div className="live-operation-list">{state.data.graph.nodes.map(n=><Button key={n.id} onClick={()=>setSelected(n.id)}>{n.label||n.id}</Button>)}
      <h3>Parent-chain issues and scenario versions</h3><Data value={state.data.issues}/><Data value={state.data.steps}/></div></>}
  </section>;
}
const BODY_TEXT={absent:'The stored text id was not found in any text table.',missing:'The text column is NULL.',
  empty:'The text is stored as an empty string.',present:'A non-empty text is stored; it is not displayed here.',
  encryption_indicated:'An encryption flag is set; whether the text is encrypted is not decided.',
  ambiguous_location:'The text id exists in more than one text table; nothing was merged.',
  no_reference:'No text id is stored for this object.'};
function BodyNote({availability,body}) {
  if (availability==='not_applicable') return <p>This kind has no code body.</p>;
  if (availability==='not_collected') return <p>Body states were not collected for this snapshot. Missing information is not proof of an empty, external or encrypted implementation.</p>;
  return <p>Body state: <strong>{(body?.state||'no_reference').replace(/_/g,' ')}</strong>. {BODY_TEXT[body?.state||'no_reference']||''}{' '}
    Only the state and length are read; text is never fetched.</p>;
}
function ObjectList({snapshot,kind,actions}) {
  const [draft,setDraft]=useState(''),[query,setQuery]=useState(''),[cursor,setCursor]=useState(''),[selected,setSelected]=useState(null),[retry,setRetry]=useState(0);
  const state=useRead(key(snapshot,kind,query,cursor,retry),s=>api.objects(snapshot,kind,query,cursor,s));
  return <><form className="live-search" onSubmit={e=>{e.preventDefault();setQuery(draft);setCursor('');setSelected(null);}}>
    <label>Object name<input value={draft} maxLength={200} onChange={e=>setDraft(e.target.value)}/></label><Button>Search objects</Button></form>
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><p>{state.data.total} matching objects · dataset {state.data.availability}</p>
      {state.data.availability==='unavailable'&&<div className="live-message" role="status">This source dataset was unavailable, not empty.<Data value={state.data.reasons}/></div>}
      <div className="live-object-layout"><section className="live-operation-list"><h3>Registered objects</h3>
        {!state.data.items.length&&<p>No objects returned for this page and filter.</p>}
        {state.data.items.map(o=><Button key={o.id} aria-pressed={o.id===selected?.id} onClick={()=>setSelected(o)}>{o.name||kind+' '+o.id}{o.version?' · version '+o.version:''}{o.body?' · body '+o.body.state.replace(/_/g,' '):''}</Button>)}
        <Pages data={state.data} cursor={cursor} setCursor={c=>{setCursor(c);setSelected(null);}}/></section>
        <section className="live-operation-list"><h3>Source metadata</h3>{selected?<><Data value={selected}/>
          <BodyNote availability={state.data.body_availability} body={selected.body}/>
          <p className="small muted">Parent/project and scenario-version keys are source metadata, not guessed hierarchy or invocation semantics.</p></>:<p>Select an object to inspect its retained metadata.</p>}</section></div>
      {kind==='load_plan'&&selected&&<LoadPlan key={selected.id} snapshot={snapshot} id={selected.id} actions={actions}/>}
    </>}
  </>;
}
export function ObjectBrowser({snapshot,artifacts,actions}) {
  const kinds=artifacts?allKinds.filter(k=>!['project','folder','package'].includes(k)):allKinds;
  const [kind,setKind]=useState(kinds[0]);
  return <section><h1>{artifacts?'Artifacts & source':'Repository explorer'}</h1>
    <p className="muted">Allowlisted metadata from this snapshot. Credentials, variable values and executable bodies are not fetched.</p>
    {!artifacts&&<Hierarchy snapshot={snapshot} actions={actions}/>}
    <div className="live-toolbar"><label>Object kind<select value={kind} onChange={e=>setKind(e.target.value)}>{kinds.map(k=><option key={k}>{k}</option>)}</select></label></div>
    <ObjectList key={kind} snapshot={snapshot} kind={kind} actions={actions}/>
  </section>;
}
