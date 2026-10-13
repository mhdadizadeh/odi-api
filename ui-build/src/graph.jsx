// Graph island: React Flow renders, ELK lays out. Semantics, quality and ids come from the API and are never
// recomputed here (docs/adr/0028). Text is always rendered as React text nodes, never as HTML.
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ReactFlow, Background, Controls, MarkerType, Handle, Position } from "@xyflow/react";
import ELK from "elkjs/lib/elk-api";
import "@xyflow/react/dist/style.css";

const elk = new ELK({ workerUrl: "vendor/elk-worker.min.js" });   // same-origin file; CSP script-src 'self'
const NODE_HEIGHT = 30;
const labelWidth = (label) => Math.max(90, Math.min(360, 16 + String(label).length * 7));

function OdiNode({ data }) {
  const cls = ["odi-node", data.resolved === false ? "unresolved" : "resolved", data.root ? "root" : "",
    data.completeness ? "c-" + data.completeness : ""].filter(Boolean).join(" ");
  return (
    <div className={cls} title={data.full} aria-label={data.full}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <span className="odi-label">{data.label}</span>
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}

function GroupNode({ data }) {
  return <div className="odi-group"><span className="odi-group-label">{data.label}</span></div>;
}

const nodeTypes = { odi: OdiNode, group: GroupNode };

// Model: { nodes: [{id, label, full, parent?, group?, resolved?, root?, completeness?}],
//          edges: [{id, source, target, dashed?, thick?}] }
async function layout(model, direction) {
  const children = new Map();
  model.nodes.forEach((n) => {
    const key = n.parent || "";
    if (!children.has(key)) children.set(key, []);
    children.get(key).push(n);
  });
  const toElk = (n) => n.group
    ? { id: n.id, layoutOptions: { "elk.padding": "[top=30,left=12,bottom=12,right=12]" },
        children: (children.get(n.id) || []).map(toElk) }
    : { id: n.id, width: labelWidth(n.label), height: NODE_HEIGHT };
  const root = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered", "elk.direction": direction, "elk.hierarchyHandling": "INCLUDE_CHILDREN",
      "elk.layered.spacing.nodeNodeBetweenLayers": "60", "elk.spacing.nodeNode": "24",
      "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
    },
    children: (children.get("") || []).map(toElk),
    edges: model.edges.map((e) => ({ id: e.id, sources: [e.source], targets: [e.target] })),
  };
  const laid = await elk.layout(root);
  const byId = new Map(model.nodes.map((n) => [n.id, n]));
  const nodes = [];
  const walk = (list, parentId) => list.forEach((l) => {
    const src = byId.get(l.id);
    if (!src) return;
    const base = { id: l.id, position: { x: l.x || 0, y: l.y || 0 }, selectable: !src.group, draggable: false };
    if (parentId) { base.parentId = parentId; base.extent = "parent"; }
    if (src.group) {
      nodes.push({ ...base, type: "group", data: { label: src.label }, style: { width: l.width, height: l.height } });
      walk(l.children || [], l.id);
    } else {
      nodes.push({ ...base, type: "odi", data: { label: src.label, full: src.full, resolved: src.resolved,
        root: src.root, completeness: src.completeness }, style: { width: l.width, height: l.height } });
    }
  });
  walk(laid.children || [], null);
  const edges = model.edges.map((e) => ({
    id: e.id, source: e.source, target: e.target, markerEnd: { type: MarkerType.ArrowClosed },
    className: ["odi-edge", e.dashed ? "dashed" : "", e.thick ? "thick" : ""].filter(Boolean).join(" "),
  }));
  return { nodes, edges };
}

function Graph({ model, direction, onSelect, onLaidOut }) {
  const [laid, setLaid] = useState({ nodes: [], edges: [], version: 0, error: null });
  useEffect(() => {
    let alive = true;
    layout(model, direction)
      .then((r) => { if (alive) { setLaid((p) => ({ ...r, version: p.version + 1, error: null })); onLaidOut && onLaidOut(r); } })
      .catch((err) => { if (alive) setLaid((p) => ({ nodes: [], edges: [], version: p.version + 1, error: String(err && err.message || err) })); });
    return () => { alive = false; };
  }, [model, direction]);
  if (laid.error) return <p className="error" role="alert">The graph could not be laid out: {laid.error}</p>;
  return (
    <ReactFlow key={laid.version} nodes={laid.nodes} edges={laid.edges} nodeTypes={nodeTypes} fitView
      nodesDraggable={false} nodesConnectable={false} elementsSelectable minZoom={0.05} maxZoom={2}
      onlyRenderVisibleElements={false}
      onNodeClick={(_, n) => { if (n.data && n.data.full && onSelect) onSelect(n.data.full); }}>
      <Background gap={20} />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}

const roots = new WeakMap();
window.OdiGraph = {
  render(container, model, options) {
    const opts = options || {};
    let root = roots.get(container);
    if (!root) { root = createRoot(container); roots.set(container, root); }
    root.render(<Graph model={model} direction={opts.direction || "RIGHT"} onSelect={opts.onSelect}
                       onLaidOut={opts.onLaidOut} />);
  },
  destroy(container) {
    const root = roots.get(container);
    if (root) { root.unmount(); roots.delete(container); }
  },
};
