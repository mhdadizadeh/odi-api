import React,{useState} from 'react';
import {createApiProvider} from './provider.js';
import {Button,useRead,ReadState,Readable} from './common.jsx';
const api=createApiProvider();
const key=(...p)=>JSON.stringify(p);
const REVIEW_HELP = {
  unknown_dialect: 'The expression text was read, but its meaning depends on an SQL dialect that the snapshot does not establish. Check the Expression tab: the original text is shown unchanged.',
  parse_error: 'The expression text did not parse. The original text is kept; check it in the Expression tab.',
  unsupported_syntax: 'Part of the expression has no supported structure and is kept as raw text inside the tree.',
  unbound_reference: 'A placeholder in the expression has no matching reference row, so it is not bound to an attribute.',
  dangling_attribute_reference: 'A stored reference points to an attribute that is not in this snapshot.',
  ambiguous_reference: 'Reference rows and the expression text disagree; neither is preferred silently.',
  property_encoding_unknown: 'A component property is stored but its encoding is not documented, so it is kept and not interpreted.',
  opaque_component: 'This component type has no interpretation rule; it stays visible as an opaque operation.',
  type_unknown: 'No stored evidence establishes the data type.',
  context_unresolved: 'The physical name could not be resolved in the selected or default context.',
  unresolved_source_column: 'A column flow starts at a source that does not resolve to a registered column.',
  no_traceable_source: 'No source could be traced for this output within the snapshot.',
  truncated_by_budget: 'A response stopped at an API limit; the hidden counts are shown where it happens.'};
const STATUS = {known: 'Known', partial: 'Partial', unknown: 'Not determined', unsupported: 'Unsupported'};
export function Overview({data,onNavigate,onOpenMapping,actions}) {
  const snapshot = data.info.snapshot_id;
  const [retry,setRetry] = useState(0), [review,setReview] = useState(null);
  const state = useRead(key(snapshot,retry),s=>api.overview(snapshot,s));
  const o = state.data;
  return <section><h1>Repository overview</h1>
    <p className="muted">Start from a mapping, or look closer where the snapshot records a limit. A limit explains what is not
      established; it does not mean an ODI job failed.</p>
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {o && <>
      <p className="live-totals">{[['mappings','Mappings'],['operations','Operations'],['datastores','Datastores'],
        ['workflow_steps','Workflow steps'],['review_items','Review items']].map(([k,l]) =>
        <span key={k}><strong>{o.totals[k]}</strong> {l}</span>)}</p>
      <div className="live-object-layout">
        <section className="live-operation-list"><h2>Start with a mapping</h2>
          {!o.start.length && <p>No mappings in this snapshot.</p>}
          <ul className="live-list">{o.start.map(m => <li key={m.id}><button className="button" onClick={() => onOpenMapping(m)}>
            <strong>{m.name || '(unnamed)'}</strong> <span className="small muted">{m.operations} operations</span>
            <span className={'chip chip-' + m.status}>{STATUS[m.status] || m.status}</span></button></li>)}</ul>
          <Button onClick={()=>onNavigate('Mapping')}>Browse all mappings</Button>
        </section>
        <section className="live-operation-list"><h2>Where to look closer</h2>
          {!o.review.length && <p>No limits are recorded for the represented objects.</p>}
          <ul className="live-list">{o.review.map(r => <li key={r.reason}>
            <button className="button" aria-pressed={review?.reason===r.reason} onClick={() => setReview(r)}>
              <strong>{r.text}</strong> <span className="small muted">{r.count} occurrence{r.count===1?'':'s'}</span>
              {r.mapping_name && <span className="small muted"> · example: {r.mapping_name}</span>}</button></li>)}</ul>
          <p className="small muted">Counts describe represented objects in this snapshot only; they are not a confidence score.</p>
          {review && <section role="region" aria-label="Review item detail" className="live-review-detail"><h3>{review.text}</h3>
            <dl className="live-dl"><dt>Reason code</dt><dd><code>{review.reason}</code></dd><dt>Occurrences</dt><dd>{review.count}</dd>
              <dt>Example</dt><dd>{review.mapping_name || 'no mapping recorded for this reason'}</dd></dl>
            <p>{REVIEW_HELP[review.reason] || 'The snapshot records this limit for the counted objects. Open an example and read the inspector evidence.'}</p>
            <p className="small muted">A review item does not mean the ODI job failed or that the mapping is wrong; it names what odiapi could not establish.</p>
            <Button disabled={review.mapping_id===null} onClick={() => onOpenMapping({id:review.mapping_id,name:review.mapping_name})}>Open example mapping</Button></section>}
        </section>
      </div></>}
    <details><summary>Snapshot datasets and availability</summary>
      <div className="live-object-layout"><section className="live-operation-list"><h2>Source row counts</h2><dl className="live-dl">
        {Object.entries(data.counts).map(([k,v])=><React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}</dl></section>
        <section className="live-operation-list"><h2>Availability and caveats</h2>
          <pre>{JSON.stringify({missing:data.missing,notes:data.notes,capabilities:data.info.capabilities},null,2)}</pre>
          <p>Counts describe this extraction, not semantic correctness or complete business coverage.</p></section></div>
    </details>
    <div className="button-row">{['Explorer','Lineage','Workflows','Quality'].map(p=><Button key={p} onClick={()=>onNavigate(p)}>Open {p}</Button>)}</div>
  </section>;
}
export function Hierarchy({snapshot,actions}) {
  const [path,setPath]=useState([]),[cursor,setCursor]=useState(''),[retry,setRetry]=useState(0),[selected,setSelected]=useState(null);
  const parent=path.at(-1)?.id||'';
  const state=useRead(key(snapshot,parent,cursor,retry),s=>api.hierarchy(snapshot,parent,cursor,s));
  return <section className="live-operation-list"><h2>Projects and folders</h2>
    <p className="small muted">Stored parent keys only. Orphaned or cyclic branches are exposed at the root with warnings.
      {state.data?.limits?.includes('mapping_folder_not_collected') ? ' Mapping folder links were not collected in this snapshot.' : ''}</p>
    <div className="button-row"><Button onClick={()=>{setPath([]);setCursor('');setSelected(null);}}>Hierarchy root</Button>
      {path.length>0&&<Button onClick={()=>{setPath(path.slice(0,-1));setCursor('');setSelected(null);}}>Parent container</Button>}</div>
    <p>{path.map(p=>p.name||p.id).join(' / ')||'Root containers'}</p>
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><p>{state.data.total} children</p>
      {Object.keys(state.data.unavailable).length>0&&<details><summary>Unavailable hierarchy datasets</summary><pre>{JSON.stringify(state.data.unavailable,null,2)}</pre></details>}
      {!state.data.items.length&&<p>No children returned for this branch.</p>}
      <ul className="live-hierarchy">{state.data.items.map(n=><li key={n.id}>
        <Button onClick={()=>setSelected(n)}>{n.name||n.id} · {n.kind}</Button>
        {['project','folder'].includes(n.kind)&&<Button aria-label={'Open container '+(n.name||n.id)} onClick={()=>{setPath([...path.slice(-63),n]);setCursor('');setSelected(null);}}>Open</Button>}
        {n.relation_state!=='stored_parent_keys'&&<span className="badge warn">{n.relation_state}</span>}</li>)}</ul>
      <div className="button-row">{cursor&&<Button onClick={()=>setCursor('')}>First children page</Button>}
        {state.data.next_cursor&&<Button onClick={()=>setCursor(state.data.next_cursor)}>More children</Button>}</div>
      {selected&&<Readable value={selected}/>}
    </>}
  </section>;
}
const STATES=['known','partial','unknown','unsupported','not_applicable'];
const DIMENSIONS=[['capture','Capture','The stored rows needed to represent the operation were read.'],
  ['parsing','Parsing','Its expressions were parsed into ordered trees; unparsed text stays visible.'],
  ['binding','Binding','Placeholders in expressions point to attributes of this snapshot.'],
  ['type_dialect','Type and dialect','Types and the SQL dialect are established from stored evidence.'],
  ['semantic_coverage','Semantic coverage','The operation kind is interpreted by a documented rule, not guessed.'],
  ['lineage_coverage','Lineage coverage','Column flows through the operation are derived by a rule.']];
const cellText=counts=>STATES.filter(s=>counts?.[s]).map(s=>counts[s]+' '+s.replace('_',' ')).join(' · ')||'no operations';
const worst=counts=>['unsupported','unknown','partial','known','not_applicable'].find(s=>counts?.[s])||'unknown';
function MappingQuality({snapshot,mapping,onOpenMapping,actions}) {
  const [retry,setRetry]=useState(0),[selected,setSelected]=useState(null);
  const state=useRead(key(snapshot,'quality-of',mapping.id,retry),s=>api.qualityOf(snapshot,mapping.id,s));
  return <section className="live-operation-list" aria-label="Mapping quality detail" role="region">
    <div className="section-header"><h2>{mapping.name||'(unnamed)'} · quality by dimension</h2>
      {onOpenMapping&&<Button onClick={()=>onOpenMapping(mapping)}>Open mapping</Button>}</div>
    <p className="small muted">Read each dimension separately. No single badge summarises a mapping, and none of this is production validation.</p>
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<><table className="live-table"><thead><tr><th>Dimension</th><th>Operations by state</th><th>What this means</th></tr></thead>
      <tbody>{DIMENSIONS.map(([d,label,text])=><tr key={d}><th scope="row">{label}</th>
        <td><span className={'chip chip-'+worst(state.data.summary[d])}>{cellText(state.data.summary[d])}</span></td><td>{text}</td></tr>)}</tbody></table>
      <h3>Operations</h3>{state.data.items.map(o=><Button key={o.id} aria-pressed={selected?.id===o.id} onClick={()=>setSelected(o)}>{o.name||o.id} · {o.kind}</Button>)}
      {selected&&<Readable value={selected}/>}</>}
  </section>;
}
export function QualityView({snapshot,actions,onOpenMapping}) {
  const [cursor,setCursor]=useState(''),[mcursor,setMcursor]=useState(''),[retry,setRetry]=useState(0),[mapping,setMapping]=useState(null);
  const state=useRead(key(snapshot,cursor,retry),s=>api.quality(snapshot,cursor,s));
  const byMapping=useRead(key(snapshot,'by-mapping',mcursor,retry),s=>api.qualityMappings(snapshot,mcursor,s));
  return <section><h1>Representation quality</h1><p className="muted">Dimension states of represented operations only. Missing dimensions are unknown. This is not production validation.</p>
    <ReadState state={byMapping} actions={actions} retry={()=>setRetry(retry+1)}/>
    {byMapping.data&&<section className="live-operation-list"><h2>Quality by mapping</h2>
      <p className="small muted">Each cell counts the mapping's operations by state for one dimension. The colour follows the least established state; it is not a score.</p>
      <div className="live-table-wrap"><table className="live-table live-matrix" aria-label="Quality by mapping"><thead><tr><th>Mapping</th>{DIMENSIONS.map(([d,label])=><th key={d}>{label}</th>)}</tr></thead>
        <tbody>{byMapping.data.items.map(m=><tr key={m.id}><th scope="row"><button className="link-button" aria-pressed={mapping?.id===m.id} onClick={()=>setMapping(m)}>{m.name||'(unnamed)'}</button>
          <div className="small muted">{m.operations} operations</div></th>
          {DIMENSIONS.map(([d])=><td key={d}><span className={'chip chip-'+worst(m.states[d])} title={cellText(m.states[d])}>{cellText(m.states[d])}</span></td>)}</tr>)}</tbody></table></div>
      <div className="button-row">{mcursor&&<Button onClick={()=>setMcursor('')}>First mappings page</Button>}
        {byMapping.data.next_cursor&&<Button onClick={()=>setMcursor(byMapping.data.next_cursor)}>More mappings</Button>}</div></section>}
    {mapping&&<MappingQuality key={mapping.id} snapshot={snapshot} mapping={mapping} onOpenMapping={onOpenMapping} actions={actions}/>}
    <ReadState state={state} actions={actions} retry={()=>setRetry(retry+1)}/>
    {state.data&&<details className="live-operation-list"><summary>Snapshot-wide distribution and all operations</summary><div className="live-object-layout"><section className="live-operation-list"><h2>Dimension distribution</h2>
      <table className="live-table"><thead><tr><th>Dimension</th>{STATES.map(s=><th key={s}>{s.replace('_',' ')}</th>)}</tr></thead>
        <tbody>{Object.entries(state.data.summary).map(([dim,counts])=><tr key={dim}><th scope="row">{dim.replace(/_/g,' ')}</th>
          {STATES.map(s=><td key={s}>{counts[s]||0}</td>)}</tr>)}</tbody></table>
      <p className="small muted">Each row counts the represented operations by state. Missing dimensions are unknown, never complete.</p></section><section className="live-operation-list"><h2>Operation review</h2>
      <p>{state.data.total} represented operations</p>
      {state.data.items.map(o=><Button key={o.id} onClick={()=>setMapping({id:o.mapping_id,name:''})}>{o.name||o.id} · {o.kind}</Button>)}
      <div className="button-row">{cursor&&<Button onClick={()=>setCursor('')}>First quality page</Button>}
        {state.data.next_cursor&&<Button onClick={()=>setCursor(state.data.next_cursor)}>More operations</Button>}</div></section></div></details>}
  </section>;
}
