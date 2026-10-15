import React, {useEffect, useState, useRef} from 'react';
import {ReactFlow, Background, Controls, Handle, Position, MarkerType} from '@xyflow/react';
import ELK from 'elkjs/lib/elk-api';
import '@xyflow/react/dist/style.css';

let elk;
const FIELD_ROWS = 12, ROW = 22, BASE_HEIGHT = 112;
/** Height ELK must reserve: fields are part of the node, so expanded nodes push their neighbours apart. */
export function nodeHeight(fields, show) {
  if (!show || !fields?.length) return BASE_HEIGHT;
  return BASE_HEIGHT + Math.min(fields.length, FIELD_ROWS) * ROW + (fields.length > FIELD_ROWS ? ROW : 0);
}
function Node({data, selected}) {
  const fields = data.fields || [];
  const ports = data.portNames && data.portNames.length ? 'Ports: ' + data.portNames.slice(0, 3).join(', ') +
    (data.portNames.length > 3 ? ' +' + (data.portNames.length - 3) : '') : 'No port details';
  return <div className={'field-node ' + (selected || data.highlight ? 'selected' : '')}>
    <Handle type="target" position={Position.Left} isConnectable={false}/>
    <header><div><div className="node-kind">{data.kind}</div><strong>{data.label || '(unnamed)'}</strong></div></header>
    {data.showFields && fields.slice(0, FIELD_ROWS).map((f, i) => <div className="node-field" key={i}
      title={f.port + ' · ' + f.direction}><span className="field-symbol">{f.direction === 'in' ? '→' : '#'}</span>
      <span>{f.name || '(unnamed)'}</span><span className="field-type">{f.type || ''}</span></div>)}
    {data.showFields && fields.length > FIELD_ROWS && <div className="node-field more">+{fields.length - FIELD_ROWS} more fields · table view</div>}
    <footer>{fields.length ? fields.length + (fields.length === 1 ? ' field' : ' fields') + (data.showFields ? '' : ' · collapsed')
      : ports} · Read only</footer>
    <Handle type="source" position={Position.Right} isConnectable={false}/>
  </div>;
}
const nodeTypes = {operation: Node};
const NO_FIELDS = Object.freeze({});   // stable identity: a fresh {} per render would re-run the layout forever
export function MappingGraph({graph, types = {}, selected = [], onSelect, fields = NO_FIELDS, showFields = false}) {
  const [laid, setLaid] = useState(null), [failed, setFailed] = useState(false);
  const [flow,setFlow] = useState(null), container = useRef(null);
  useEffect(() => {
    let alive = true;
    setLaid(null); setFailed(false);
    elk ??= new ELK({workerUrl: '/vendor/elk-worker.min.js'});
    elk.layout({id: 'root', layoutOptions: {'elk.algorithm': 'layered', 'elk.direction': 'RIGHT',
      'elk.layered.spacing.nodeNodeBetweenLayers': '65'},
      children: graph.nodes.map(n => ({id: n.id, width: 206, height: nodeHeight(fields[n.id], showFields)})),
      edges: graph.edges.map(e => ({id: e.id, sources: [e.source], targets: [e.target]})),
    }).then(result => {if (alive) setLaid(result.children);}).catch(() => {if (alive) setFailed(true);});
    return () => {alive = false;};
  }, [graph, fields, showFields]);
  useEffect(() => {
    if (!flow || !container.current || !laid) return;
    const observer = new ResizeObserver(() => flow.fitView({padding:0.16,maxZoom:1}));
    observer.observe(container.current);
    return () => observer.disconnect();
  }, [flow,laid]);
  if (failed) return <p role="alert" className="empty">Layout unavailable. Use the operation list below.</p>;
  if (!laid) return <p role="status" className="empty">Arranging graph…</p>;
  const byId = new Map(graph.nodes.map(n => [n.id,n]));
  const nodes = laid.map(n => ({id:n.id, type:'operation', position:{x:n.x,y:n.y}, selected:selected.includes(n.id),
    data:{label:byId.get(n.id).label, kind:types[n.id] || byId.get(n.id).kind,
      ports:byId.get(n.id).ports.length, portNames:byId.get(n.id).ports.map(p => p.name).filter(Boolean),
      highlight:selected.includes(n.id), fields:fields[n.id], showFields}}));
  const edges = graph.edges.map(e => ({...e, type:'smoothstep', markerEnd:{type:MarkerType.ArrowClosed},
    style:e.kind==='control'?{stroke:e.label==='failure'?'#bd6b55':'#087f8c',strokeDasharray:e.label==='failure'?'5 5':undefined}:undefined}));
  return <div className="graph-inner" ref={container}><ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView minZoom={0.05} maxZoom={1.7} onInit={setFlow}
    nodesDraggable={false} nodesConnectable={false} deleteKeyCode={null} onNodeClick={(_,n) => onSelect(n.id)}>
    <Background gap={20} color="#d8e2e9"/><Controls showInteractive={false}/>
  </ReactFlow></div>;
}
