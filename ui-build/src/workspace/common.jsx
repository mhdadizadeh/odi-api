import React, {useEffect,useState} from 'react';
export function Button({children,primary,...props}) {
  return <button className={primary?'button-primary':'button'} {...props}>{children}</button>;
}
export function useRead(key,load) {
  const [state,setState]=useState({});
  useEffect(()=>{
    if(!key)return;
    const c=new AbortController();setState({key,pending:true});
    load(c.signal).then(data=>{if(!c.signal.aborted)setState({key,data});})
      .catch(error=>{if(!c.signal.aborted)setState({key,error});});
    return()=>c.abort();
  },[key]);
  return !key?{}:state.key===key?state:{pending:true};
}
export function Failure({error,onReload,onExpired,onRetry}) {
  useEffect(()=>{if(error?.status===401)onExpired?.();},[error,onExpired]);
  if(!error)return null;
  return <div role="alert" className="live-message"><p>{error.message}</p>
    {error.status===409?<Button onClick={onReload}>Reload current snapshot</Button>
      :error.status!==401&&onRetry?<Button onClick={onRetry}>Retry</Button>:null}</div>;
}
export function ReadState({state,actions,retry}) {
  return <>{state.pending&&<p className="empty" role="status">Loading…</p>}
    <Failure error={state.error} {...actions} onRetry={retry}/></>;
}
const LABELS={id:'Id',name:'Name',kind:'Kind',key:'Key',label:'Label',namespace:'Data server',schema:'Schema',catalog:'Catalog',
  table:'Table',column:'Column',context:'Context',placement:'Placement',logical:'Logical object',rule_id:'Rule',rule_version:'Rule version',
  inputs:'Evidence inputs',states:'States',reasons:'Reasons',validation:'Validation',quality:'Quality',evidence:'Evidence',
  local_only:'Local only',raw_type:'Stored type',on_success:'On success',on_failure:'On failure',retry_count:'Retry count',
  retry_interval:'Retry interval',invokes:'Invokes',parent_id:'Parent',folder_id:'Folder',project_id:'Project',version:'Version',
  mapping_id:'Mapping',position:'Position',resolved:'Resolved',completeness:'Completeness',body:'Body',state:'State',length:'Length'};
const label=k=>LABELS[k]||String(k).replace(/_/g,' ').replace(/^./,c=>c.toUpperCase());
function scalar(v) {
  if (v===null||v===undefined||v==='') return <span className="muted">not stored</span>;
  if (typeof v==='boolean') return v?'yes':'no';
  return String(v);
}
/** Readable fields of an API object: names become labels, nesting stays bounded, nothing is reinterpreted. */
export function Fields({value,depth=0,limit=50}) {
  if (value===null||value===undefined||typeof value!=='object') return <p>{scalar(value)}</p>;
  if (Array.isArray(value)) {
    if (!value.length) return <p className="muted">none</p>;
    if (value.every(v=>v===null||typeof v!=='object')) return <p>{value.map(scalar).join(', ')}</p>;
    // Stored parameters arrive as [name, value] pairs; show them as named fields.
    if (value.every(v=>Array.isArray(v)&&v.length===2&&typeof v[0]==='string'&&(v[1]===null||typeof v[1]!=='object')))
      return <dl className="live-dl">{value.slice(0,limit).map(([k,v],i)=><React.Fragment key={i}><dt>{label(k)}</dt><dd>{scalar(v)}</dd></React.Fragment>)}</dl>;
    // Deep items collapse to their stored values in order (for example "SNP_STEP / 1"); names stay in the detail.
    const compact=v=>v&&typeof v==='object'?Object.values(v).filter(x=>x!==null&&typeof x!=='object').join(' / ')||'nested item':scalar(v);
    return <><ol className="live-fields-list">{value.slice(0,limit).map((v,i)=><li key={i}>{depth>=1
      ? compact(v) : <Fields value={v} depth={depth+1} limit={limit}/>}</li>)}</ol>
      {value.length>limit&&<p className="small muted">{value.length-limit} more in the technical detail.</p>}</>;
  }
  const entries=Object.entries(value);
  if (!entries.length) return <p className="muted">none</p>;
  return <dl className="live-dl">{entries.map(([k,v])=><React.Fragment key={k}><dt>{label(k)}</dt>
    <dd>{v!==null&&typeof v==='object'?(depth>=2?<span className="muted">see technical detail</span>:<Fields value={v} depth={depth+1} limit={limit}/>):scalar(v)}</dd>
  </React.Fragment>)}</dl>;
}
/** The unmodified API document, closed by default; for support and comparison, not for reading. */
export function TechnicalDetail({value,title='Technical detail'}) {
  return <details className="live-technical"><summary>{title}</summary><pre className="live-data-raw">{JSON.stringify(value,null,2)}</pre></details>;
}
export function Readable({value,title}) {
  return <><Fields value={value}/><TechnicalDetail value={value} title={title}/></>;
}
