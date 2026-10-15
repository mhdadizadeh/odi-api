import React, {
  useState,
  useEffect,
  useMemo,
  useRef,
  useCallback,
} from "react";
import { createRoot } from "react-dom/client";
import {
  ReactFlow,
  Background,
  Controls,
  Handle,
  Position,
  MarkerType,
  useReactFlow,
  ReactFlowProvider,
} from "@xyflow/react";
import ELK from "elkjs/lib/elk-api";
import "@xyflow/react/dist/style.css";
import "./style.css";
import {
  objects,
  expressions,
  nodeRecords,
  mappingEdges,
  lineageRecords,
  workflowRecords,
  qualityRows,
  demoProvider,
} from "./fixtures.js";
import { tourSteps } from "./tour-steps.js";

const TOUR_VERSION = "product-tour:v1";
const readStore = (key, fallback) => {
  if (window.odiapiTourBridge) return window.odiapiTourBridge.read(key, fallback);
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
};
const saveStore = (key, value) => {
  if (window.odiapiTourBridge) return window.odiapiTourBridge.write(key, value);
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* private/storage-limited browser */
  }
};
const paths = {
  overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  explorer: "M3 7h7l2-3h9v16H3z",
  mapping: "M3 4h6v5H3z M15 15h6v5h-6z M9 6h8v9 M6 9v8h9",
  lineage: "M4 4h5v5H4z M15 3h5v5h-5z M15 16h5v5h-5z M9 6h3v12h3 M12 6h3",
  workflows: "M4 4h6v5H4z M15 4h6v5h-6z M10 6h5 M7 9v9h8 M15 15h6v6h-6z",
  quality: "M12 3l8 3v6c0 5-8 9-8 9s-8-4-8-9V6z M8 12l3 3 5-6",
  help: "M9 8a3 3 0 1 1 5 2c-2 1-2 2-2 4 M12 18h.01 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0",
  search: "M21 21l-5-5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
  database:
    "M3 6c0-4 18-4 18 0s-18 4-18 0 M3 6v12c0 4 18 4 18 0V6 M3 12c0 4 18 4 18 0",
  merge: "M4 4l8 8 8-8 M12 12v9 M9 18l3 3 3-3",
  formula: "M6 20l4-16h8 M5 9h10 M16 14l5 6 M21 14l-5 6",
  chevron: "M9 5l7 7-7 7",
  arrow: "M4 12h16 M14 6l6 6-6 6",
  close: "M6 6l12 12 M18 6L6 18",
  play: "M8 4l12 8-12 8z",
  pause: "M8 5v14 M16 5v14",
  check: "M5 12l5 5L20 7",
  clock: "M12 7v5l4 2 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0",
  refresh: "M20 8a9 9 0 1 0 1 7 M20 3v5h-5",
  warning: "M12 3L2 21h20z M12 9v5 M12 18h.01",
  file: "M5 2h9l5 5v15H5z M14 2v6h5 M8 12h8 M8 16h6",
  calendar: "M4 5h16v16H4z M8 2v6 M16 2v6 M4 10h16",
  chart: "M4 3v18h17 M8 16v-5 M13 16V7 M18 16v-8",
  link: "M10 14l4-4 M8 16l-2 2a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0 M16 8l2-2a4 4 0 0 1 6 6l-5 5a4 4 0 0 1-6 0",
  note: "M4 3h16v18H4z M8 8h8 M8 12h8 M8 16h5",
};
function Icon({ name, size = 18, ...rest }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...rest}
    >
      <path d={paths[name] || paths.file} />
    </svg>
  );
}
function Badge({ value }) {
  const kind = /partial|unknown|unbound|unavailable/i.test(value)
    ? "warn"
    : /unsupported|external|stale/i.test(value)
      ? "neutral"
      : /unreviewed|pending/i.test(value)
        ? "pending"
        : "good";
  return (
    <span className={"badge " + kind}>
      <span className="status-dot" />
      {value}
    </span>
  );
}
function Button({ children, icon, primary = false, className = "", ...props }) {
  return (
    <button
      className={`${primary ? "button-primary" : "button"} ${className}`}
      {...props}
    >
      {icon && <Icon name={icon} size={16} />} {children}
    </button>
  );
}
function FieldNode({ data, selected }) {
  return (
    <div
      className={`field-node ${selected || data.selected ? "selected" : ""} ${data.status === "Partial" ? "partial" : ""}`}
    >
      <Handle
        type="target"
        position={Position.Left}
        id="node"
        isConnectable={false}
      />
      <header>
        <span
          className={"node-icon " + (data.icon === "formula" ? "teal" : "")}
        >
          <Icon name={data.icon} />
        </span>
        <div>
          <div className="node-kind">{data.kind}</div>
          <strong>{data.label}</strong>
        </div>
        <span
          className={
            "node-status " + (data.status === "Known" ? "good" : "warn")
          }
          title={data.status}
        />
      </header>
      {data.detail && <div className="node-detail">{data.detail}</div>}
      {data.expanded &&
        data.fields?.map((f, i) => (
          <div
            className={"node-field " + (data.field === f ? "active" : "")}
            key={f}
            role="button"
            tabIndex={0}
            aria-label={`Inspect field ${f}`}
            onClick={(e) => {
              e.stopPropagation();
              data.onField?.(f);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                e.stopPropagation();
                data.onField?.(f);
              }
            }}
          >
            <Handle
              type="target"
              position={Position.Left}
              id={f}
              isConnectable={false}
            />
            <span className="field-symbol">{i === 0 ? "#" : "ƒ"}</span>
            <span>{f}</span>
            <span className="field-type">
              {f.includes("amount") || f === "quantity" || f === "unit_price"
                ? "num"
                : "str"}
            </span>
            <Handle
              type="source"
              position={Position.Right}
              id={f}
              isConnectable={false}
            />
          </div>
        ))}
      <footer>
        {data.expanded
          ? `${data.fields?.length || 0} fields`
          : data.fields?.length
            ? `${data.fields.length} fields · collapsed`
            : data.status}
        <span>{data.kind === "Failure path" ? "Failure" : "Read only"}</span>
      </footer>
      <Handle
        type="source"
        position={Position.Right}
        id="node"
        isConnectable={false}
      />
    </div>
  );
}
const nodeTypes = { field: FieldNode };
let elkInstance;
function GraphContent({
  records,
  edges,
  semantic = false,
  selected,
  onSelect,
  expanded = true,
  field = "",
  compact = false,
}) {
  const [nodes, setNodes] = useState([]),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(true);
  const { fitView } = useReactFlow();
  useEffect(() => {
    let alive = true;
    setBusy(true);
    setError("");
    elkInstance ??= new ELK({ workerUrl: typeof __ODI_WORKER_URL__ !== 'undefined' ? __ODI_WORKER_URL__ : "./assets/elk-worker.min.js" });
    const graph = {
      id: "root",
      layoutOptions: {
        "elk.algorithm": "layered",
        "elk.direction": "RIGHT",
        "elk.spacing.nodeNode": "36",
        "elk.layered.spacing.nodeNodeBetweenLayers": "52",
        "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
      },
      children: records.map((r) => ({
        id: r.id,
        width: 206,
        height: expanded && r.fields?.length ? 100 + r.fields.length * 27 : 108,
      })),
      edges: edges.map((e) => ({
        id: e.id,
        sources: [e.source],
        targets: [e.target],
      })),
    };
    elkInstance
      .layout(graph)
      .then((out) => {
        if (!alive) return;
        setNodes(
          out.children.map((n) => ({
            id: n.id,
            type: "field",
            position: { x: n.x, y: n.y },
            draggable: false,
            data: {
              ...records.find((r) => r.id === n.id),
              label:
                (semantic
                  ? records.find((r) => r.id === n.id).standard
                  : null) || records.find((r) => r.id === n.id).native,
              kind:
                (semantic
                  ? records.find((r) => r.id === n.id).semantic
                  : null) || records.find((r) => r.id === n.id).kind,
              expanded,
            },
          })),
        );
        setBusy(false);
        setTimeout(
          () =>
            alive &&
            fitView({ padding: compact ? 0.1 : 0.16, duration: 0, maxZoom: 1 }),
          70,
        );
      })
      .catch(() => {
        if (alive) {
          setBusy(false);
          setError(
            "Layout could not be completed. Use the table view and retry.",
          );
        }
      });
    return () => {
      alive = false;
    };
  }, [records, edges, semantic, expanded, compact, fitView]);
  const viewNodes = useMemo(
    () =>
      nodes.map((n) => ({
        ...n,
        selected: n.id === selected,
        data: {
          ...n.data,
          selected: n.id === selected,
          field: n.id === selected ? field : "",
          onField: (f) => onSelect?.(n.id, f),
        },
      })),
    [nodes, selected, field, onSelect],
  );
  const viewEdges = useMemo(
    () =>
      edges.map((e) => ({
        ...e,
        type: "smoothstep",
        sourceHandle: expanded ? e.sourceHandle || "node" : "node",
        targetHandle: expanded ? e.targetHandle || "node" : "node",
        label: e.label || "",
        animated: false,
        style: {
          stroke: e.failure
            ? "#bd6b55"
            : selected === e.source || selected === e.target
              ? "#087f8c"
              : "#93a9b9",
          strokeWidth:
            selected === e.source || selected === e.target ? 2.3 : 1.4,
          strokeDasharray: e.failure ? "5 5" : undefined,
        },
        labelStyle: { fontSize: 11, fill: "#60758a" },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: e.failure ? "#bd6b55" : "#6b8b9d",
          width: 16,
          height: 16,
        },
      })),
    [edges, expanded, selected],
  );
  return (
    <div className="graph-inner" aria-label="Interactive graph">
      {busy && (
        <div className="graph-message" role="status">
          Arranging graph…
        </div>
      )}
      {error ? (
        <div role="alert" className="empty">
          {error}
        </div>
      ) : (
        <ReactFlow
          nodes={viewNodes}
          edges={viewEdges}
          nodeTypes={nodeTypes}
          onNodeClick={(_, n) => onSelect?.(n.id)}
          nodesConnectable={false}
          nodesDraggable={false}
          minZoom={0.18}
          maxZoom={1.7}
          fitView
          deleteKeyCode={null}
          proOptions={{ hideAttribution: false }}
        >
          <Background color="#d8e2e9" gap={20} size={1} />
          <Controls showInteractive={false} />
        </ReactFlow>
      )}
    </div>
  );
}
function Graph(props) {
  return (
    <ReactFlowProvider>
      <GraphContent {...props} />
    </ReactFlowProvider>
  );
}

const workflowEdges = [
  { id: "w1", source: "date", target: "load", label: "Success" },
  { id: "w2", source: "load", target: "publish", label: "Success" },
  {
    id: "w3",
    source: "load",
    target: "failure",
    label: "Failure",
    failure: true,
  },
];
const lineageEdges = [
  {
    id: "l1-price",
    source: "orders",
    target: "facts",
    sourceHandle: "unit_price",
    targetHandle: "line_amount",
  },
  {
    id: "l1",
    source: "orders",
    target: "facts",
    sourceHandle: "quantity",
    targetHandle: "line_amount",
  },
  {
    id: "l2",
    source: "facts",
    target: "daily",
    sourceHandle: "line_amount",
    targetHandle: "revenue",
  },
  {
    id: "l3",
    source: "daily",
    target: "report",
    sourceHandle: "revenue",
    targetHandle: "revenue",
  },
];
const navs = [
  ["overview", "Overview"],
  ["explorer", "Explorer"],
  ["mapping", "Mapping"],
  ["lineage", "Lineage"],
  ["workflows", "Workflows"],
  ["quality", "Quality"],
];
const defaultState = {
  page: "overview",
  view: "native",
  selected: "calculate",
  inspector: "fields",
  expr: "multiply",
  context: "PROD",
  expanded: true,
  graphMode: "graph",
  impact: false,
};

function App() {
  const [state, setState] = useState(defaultState),
    [query, setQuery] = useState(""),
    [welcome, setWelcome] = useState(
      !readStore("odiapi-demo:invitation-dismissed", false),
    );
  const [toast, setToast] = useState(""),
    [snapshot, setSnapshot] = useState("current"),
    [tour, setTour] = useState(null),
    [language, setLanguage] = useState(
      readStore("odiapi-demo:tour-language", "fa"),
    );
  const [notes, setNotes] = useState(readStore("odiapi-demo:notes", [])),
    [note, setNote] = useState(""),
    [sidebar, setSidebar] = useState(false),
    [inspectorWidth, setInspectorWidth] = useState(300);
  const [artifact, setArtifact] = useState("procedure"),
    [kindFilter, setKindFilter] = useState("All objects");
  const shellRef = useRef(null),
    startRef = useRef(null),
    [rect, setRect] = useState(null),
    [targetFailed, setTargetFailed] = useState(false),
    [tourRetry, setTourRetry] = useState(0),
    [delay, setDelay] = useState(18000),
    [hidden, setHidden] = useState(document.hidden);
  const patch = useCallback(
    (value) => setState((old) => ({ ...old, ...value })),
    [],
  );
  const notify = useCallback((message) => {
    setToast(message);
  }, []);
  useEffect(() => {
    if (toast) {
      const id = setTimeout(() => setToast(""), 4500);
      return () => clearTimeout(id);
    }
  }, [toast]);
  const step = tour ? tourSteps[tour.index] : null;
  const isFa = language === "fa";
  const say = (fa, en) => (isFa ? fa : en);
  const startTour = (index = 0, sequence = null) => {
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    setTour({
      index,
      sequence: sequence || tourSteps.map((_, i) => i),
      auto: !reduced,
      exploring: false,
    });
    setNote("");
  };
  useEffect(() => {
    const p = new URLSearchParams(location.search);
    const i = tourSteps.findIndex((s) => s.id === p.get("step"));
    if (p.get("tour") === "product" && i >= 0) {
      startTour(i);
    }
  }, []);
  useEffect(() => {
    const f = () => setHidden(document.hidden);
    document.addEventListener("visibilitychange", f);
    return () => document.removeEventListener("visibilitychange", f);
  }, []);
  useEffect(() => {
    if (!step) return;
    const next = { page: step.page, expanded: true, graphMode: "graph" };
    if (step.page === "lineage")
      Object.assign(next, {
        lineageDirection: "downstream",
        depth: "3",
        lineageSelected: "orders",
        lineageField: "",
      });
    if (step.page === "workflows")
      Object.assign(next, {
        workflowView: "package",
        workflowSelected: "load",
      });
    if (step.action === "native") next.view = "native";
    if (step.action === "standard") next.view = "standard";
    if (step.action === "compare") next.view = "compare";
    if (step.action === "expression") {
      next.view = "standard";
      next.inspector = "expression";
      next.expr = step.id === "T08" ? "precedence" : "multiply";
      next.selected = "calculate";
    }
    if (step.action === "physical") {
      next.view = "native";
      next.inspector = "physical";
      next.context = "PROD";
    }
    if (step.action === "impact") next.impact = true;
    setState((s) => ({ ...s, ...next }));
    setRect(null);
    setTargetFailed(false);
    setNote("");
    saveStore("odiapi-demo:tour-progress", {
      version: TOUR_VERSION,
      index: tour.index,
      finished: false,
    });
    const u = new URL(location.href);
    u.searchParams.set("tour", "product");
    u.searchParams.set("step", step.id);
    history.replaceState(null, "", u);
  }, [tour?.index, tourRetry]);
  useEffect(() => {
    if (!step || tour.exploring) return;
    let tries = 0,
      observer,
      scrolled = false;
    const measure = () => {
      const el = document.querySelector(`[data-tour-id="${step.target}"]`);
      if (!el) return false;
      let r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) return false;
      if (!scrolled && (r.top < 10 || r.bottom > innerHeight - 10)) {
        scrolled = true;
        el.scrollIntoView({
          block: r.height > innerHeight * 0.65 ? "start" : "center",
          behavior: "instant",
        });
        r = el.getBoundingClientRect();
      }
      setRect({ top: r.top, left: r.left, width: r.width, height: r.height });
      return true;
    };
    const id = setInterval(() => {
      if (measure()) {
        clearInterval(id);
        const el = document.querySelector(`[data-tour-id="${step.target}"]`);
        observer = new ResizeObserver(measure);
        observer.observe(el);
      } else if (++tries > 45) {
        clearInterval(id);
        setTargetFailed(true);
        setTour((t) => (t ? { ...t, auto: false } : t));
      }
    }, 100);
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => {
      clearInterval(id);
      observer?.disconnect();
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [tour?.index, tour?.exploring, state.page, state.view, tourRetry]);
  const advance = useCallback((delta) => {
    setTour((t) => {
      if (!t) return null;
      const p = t.sequence.indexOf(t.index);
      if (p + delta >= t.sequence.length) return { ...t, auto: false };
      return { ...t, index: t.sequence[Math.max(0, p + delta)] };
    });
  }, []);
  useEffect(() => {
    if (!tour?.auto || tour.exploring || hidden || !rect || targetFailed)
      return;
    const id = setTimeout(() => advance(1), delay);
    return () => clearTimeout(id);
  }, [
    tour?.index,
    tour?.auto,
    tour?.exploring,
    hidden,
    rect?.width,
    targetFailed,
    delay,
    advance,
  ]);
  const exitTour = useCallback(
    (finished = false) => {
      if (tour)
        saveStore("odiapi-demo:tour-progress", {
          version: TOUR_VERSION,
          index: tour.index,
          finished,
        });
      setTour(null);
      setRect(null);
      const u = new URL(location.href);
      u.searchParams.delete("tour");
      u.searchParams.delete("step");
      history.replaceState(null, "", u);
      setTimeout(() => startRef.current?.focus(), 0);
      if (finished)
        notify("Tour complete. Explore freely or leave feedback in Help.");
    },
    [tour, notify],
  );
  const dialogRef = useRef(null);
  useEffect(() => {
    if (!tour || tour.exploring) {
      shellRef.current?.removeAttribute("inert");
      return;
    }
    shellRef.current?.setAttribute("inert", "");
    const id = setTimeout(() => dialogRef.current?.focus(), 50);
    const keys = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        exitTour();
      }
      if (e.key === "Tab") {
        const items = Array.from(
          dialogRef.current?.querySelectorAll(
            "button,select,textarea,a[href]",
          ) || [],
        ).filter((x) => !x.disabled);
        if (!items.length) return;
        const i = items.indexOf(document.activeElement);
        if (e.shiftKey && i <= 0) {
          e.preventDefault();
          items.at(-1).focus();
        } else if (!e.shiftKey && (i === items.length - 1 || i < 0)) {
          e.preventDefault();
          items[0].focus();
        }
      }
    };
    document.addEventListener("keydown", keys);
    return () => {
      clearTimeout(id);
      document.removeEventListener("keydown", keys);
      shellRef.current?.removeAttribute("inert");
    };
  }, [tour?.index, tour?.exploring, exitTour]);
  const navigate = (page) => {
    patch({ page });
    setSidebar(false);
  };
  const results = demoProvider
    .search(query)
    .filter((x) => kindFilter === "All objects" || x.kind === kindFilter);
  const physical = demoProvider.physical(state.context);
  const expr = expressions[state.expr];
  const selected =
    nodeRecords.find((n) => n.id === state.selected) || nodeRecords[3];
  const selectedLineage =
    lineageRecords.find((n) => n.id === state.lineageSelected) ||
    lineageRecords[0];
  const impactedRecords = lineageRecords.slice(
    lineageRecords.findIndex((n) => n.id === selectedLineage.id) + 1,
  );
  const selectMappingNode = (id, field) =>
    patch({
      selected: id,
      selectedField: field || "",
      ...(id === "calculate" && field
        ? {
            inspector: "expression",
            expr: field === "discount_amount" ? "unknown" : "multiply",
          }
        : { inspector: "fields" }),
    });
  const nextStep =
    tour && tour.sequence.indexOf(tour.index) < tour.sequence.length - 1;
  const saveNote = () => {
    if (!note.trim()) return;
    const n = {
      step: step.id,
      version: TOUR_VERSION,
      text: note.trim(),
      createdAt: new Date().toISOString(),
    };
    const updated = [...notes, n];
    setNotes(updated);
    saveStore("odiapi-demo:notes", updated);
    setNote("");
    notify(say(`یادداشت ${step.id} ذخیره شد.`, `Note saved for ${step.id}.`));
  };
  const exportNotes = () => {
    const payload = {
      workspace: "synthetic-preview",
      tourVersion: TOUR_VERSION,
      notes,
    };
    const link = document.createElement("a");
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      }),
    );
    link.href = url;
    link.download = "odiapi-design-feedback.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const resume = readStore("odiapi-demo:tour-progress", null);
  const copyStep = async () => {
    try {
      await navigator.clipboard.writeText(location.href);
      notify(say("پیوند این مرحله کپی شد.", "Step link copied."));
    } catch {
      notify(
        say(
          "پیوند مرحله در نوار آدرس مرورگر آماده کپی است.",
          "Copy this step link from the browser address bar.",
        ),
      );
    }
  };
  const subgraph = useMemo(() => {
    const records = lineageRecords.slice(
      0,
      state.lineageDirection === "upstream"
        ? 2
        : Math.min(Number(state.depth || 3) + 1, 4),
    );
    const ids = new Set(records.map((record) => record.id));
    return {
      records,
      edges: lineageEdges.filter(
        (edge) => ids.has(edge.source) && ids.has(edge.target),
      ),
    };
  }, [state.lineageDirection, state.depth]);

  function Inspector() {
    return (
      <aside
        className="inspector"
        style={{ width: inspectorWidth }}
        aria-label="Object inspector"
      >
        <div className="inspector-top">
          <span>Inspector</span>
          <button
            className="icon-button"
            title="Resize inspector"
            aria-label="Resize inspector"
            onClick={() => setInspectorWidth((w) => (w === 300 ? 380 : 300))}
          >
            <Icon name="explorer" size={15} />
          </button>
        </div>
        <div className="inspector-heading">
          <div className="node-kind">
            {state.view === "native" ? selected.kind : selected.semantic}
          </div>
          <h2>
            {state.view === "native" ? selected.native : selected.standard}
          </h2>
          <Badge value={selected.status} />
        </div>
        <div
          className="inspector-tabs"
          role="tablist"
          aria-label="Inspector section"
        >
          {["fields", "expression", "evidence", "quality", "physical"].map(
            (t) => (
              <button
                key={t}
                role="tab"
                aria-selected={state.inspector === t}
                onClick={() => patch({ inspector: t })}
              >
                {t[0].toUpperCase() + t.slice(1)}
              </button>
            ),
          )}
        </div>
        <div className="inspector-content" data-tour-id="expression-inspector">
          {state.inspector === "fields" && (
            <>
              <h3>Output fields</h3>
              <p className="muted">
                Select a field to inspect its computation.
              </p>
              {selected.fields.map((f) => (
                <button
                  className="field-choice"
                  key={f}
                  onClick={() =>
                    patch({
                      expr: f.includes("discount") ? "unknown" : "multiply",
                      inspector: "expression",
                    })
                  }
                >
                  <Icon name="formula" size={15} />
                  <span>{f}</span>
                  <Icon name="chevron" size={13} />
                </button>
              ))}
              <div className="info-note">
                Selection stays linked when switching between ODI and semantic
                views.
              </div>
            </>
          )}
          {state.inspector === "expression" && (
            <>
              <div className="section-label">Expression examples</div>
              <select
                aria-label="Expression example"
                value={state.expr}
                onChange={(e) => patch({ expr: e.target.value })}
              >
                {Object.entries(expressions).map(([k, v]) => (
                  <option value={k} key={k}>
                    {v.label}
                  </option>
                ))}
              </select>
              <h3>Original expression</h3>
              <pre className="expression-code">{expr.raw}</pre>
              <div className="detail-row">
                <span>Declared type</span>
                <strong>{expr.type}</strong>
              </div>
              <div className="detail-row">
                <span>Scope</span>
                <strong>Calculate totals</strong>
              </div>
              <h3>Ordered syntax tree</h3>
              <div className="expression-tree" data-tour-id="expression-tree">
                <div className="tree-root">
                  <span>{expr.symbol}</span>
                  {expr.operator}
                </div>
                <div className="tree-children">
                  {expr.operands.map((f, i) => (
                    <div key={f}>
                      <span className="tree-order">{i + 1}</span>
                      <code>{f}</code>
                      <small>
                        {f.includes("adjustment")
                          ? "Partial binding"
                          : "Orders · bound input"}
                      </small>
                      {f.startsWith("add(") && (
                        <div className="tree-children nested-expression">
                          <div>
                            <span className="tree-order">1</span>
                            <code>quantity</code>
                            <small>Orders · bound input</small>
                          </div>
                          <div>
                            <span className="tree-order">2</span>
                            <code>adjustment</code>
                            <small>Unbound reference</small>
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
              <p className="muted">{expr.note}</p>
              <Button
                icon="link"
                onClick={() => patch({ inspector: "evidence" })}
              >
                See evidence
              </Button>
            </>
          )}
          {state.inspector === "evidence" && (
            <>
              <h3>Why this result?</h3>
              <p>
                The amount field is traced to the ordered inputs of its
                expression, not to a name match.
              </p>
              <dl className="evidence-list">
                <dt>Source</dt>
                <dd>
                  Synthetic expression #
                  {104 + Object.keys(expressions).indexOf(state.expr)}
                </dd>
                <dt>Rule</dt>
                <dd>
                  {state.expr === "unknown"
                    ? "No semantic rule — unsupported function"
                    : `expression.${expr.operator} · v1`}
                </dd>
                <dt>Input 1</dt>
                <dd>
                  {state.expr === "unknown"
                    ? "Orders.order_id → external function reference"
                    : `${expr.operands[0]} → Calculate totals`}
                </dd>
                {expr.operands[1] && (
                  <>
                    <dt>Input 2</dt>
                    <dd>{expr.operands[1]} → Calculate totals</dd>
                  </>
                )}
                <dt>Snapshot</dt>
                <dd>{demoProvider.snapshot}</dd>
              </dl>
              <div className="info-note">
                All locators shown here are invented. Real source locators will
                stay inside production.
              </div>
            </>
          )}
          {state.inspector === "quality" && (
            <>
              <h3>Quality by dimension</h3>
              {qualityRows.map(([label, status]) => (
                <div className="quality-item" key={label}>
                  <span>{label}</span>
                  <Badge value={status} />
                </div>
              ))}
              <p className="muted">
                A successful parse does not prove that the expression's behavior
                is fully understood.
              </p>
            </>
          )}
          {state.inspector === "physical" && (
            <>
              <h3>Physical binding</h3>
              <Badge value={state.context + " · fixture"} />
              <dl className="evidence-list">
                <dt>Orders</dt>
                <dd>{physical.orders}</dd>
                <dt>Order facts</dt>
                <dd>{physical.facts}</dd>
                <dt>Technology</dt>
                <dd>{physical.technology}</dd>
              </dl>
              <div className="info-note">
                This is configured placement. No execution history or actual
                runtime location is inferred.
              </div>
            </>
          )}
        </div>
      </aside>
    );
  }

  function Mapping() {
    return (
      <>
        <div className="page-heading">
          <div>
            <div className="breadcrumb">
              Commerce <span>/</span> Transform <span>/</span> Mapping
            </div>
            <h1>
              Build order totals <Badge value="Partial" />
            </h1>
            <p>Follow the calculation from its ODI structure to its meaning.</p>
          </div>
          <div data-tour-id="context-selector">
            <label className="control-label">
              Physical context
              <select
                aria-label="Physical context"
                value={state.context}
                onChange={(e) =>
                  patch({ context: e.target.value, inspector: "physical" })
                }
              >
                <option>PROD</option>
                <option>DEV</option>
              </select>
            </label>
          </div>
        </div>
        <div className="workbench">
          <div className="workbench-main">
            <div className="view-toolbar">
              <div
                className="segmented"
                data-tour-id="representation-tabs"
                aria-label="Representation"
              >
                {[
                  ["native", "ODI view"],
                  ["standard", "Semantic view"],
                  ["compare", "Compare"],
                ].map(([v, l]) => (
                  <button
                    key={v}
                    aria-pressed={state.view === v}
                    onClick={() => patch({ view: v })}
                  >
                    {l}
                  </button>
                ))}
              </div>
              <button
                className="text-button"
                onClick={() =>
                  patch({
                    graphMode: state.graphMode === "graph" ? "table" : "graph",
                  })
                }
              >
                {state.graphMode === "graph" ? "Table view" : "Graph view"}
              </button>
            </div>
            <div className="canvas-header">
              <span>
                <span className="status-dot good" />
                {state.view === "native"
                  ? "ODI logical components"
                  : state.view === "standard"
                    ? "Tool-independent operations"
                    : "Same evidence, linked selection"}
              </span>
              <button
                className="text-button"
                onClick={() => patch({ expanded: !state.expanded })}
              >
                {state.expanded ? "Collapse fields" : "Expand fields"}
              </button>
            </div>
            <div
              data-tour-id="graph-canvas"
              className={
                "graph-canvas " + (state.view === "compare" ? "compare" : "")
              }
            >
              {state.graphMode === "table" ? (
                <div className="graph-table">
                  <table>
                    <thead>
                      <tr>
                        <th>ODI component</th>
                        <th>Semantic operation</th>
                        <th>Quality</th>
                      </tr>
                    </thead>
                    <tbody>
                      {nodeRecords.map((n) => (
                        <tr key={n.id}>
                          <td>
                            <button
                              className="text-button"
                              onClick={() => patch({ selected: n.id })}
                            >
                              {n.native}
                            </button>
                          </td>
                          <td>
                            {n.semantic} · {n.standard}
                          </td>
                          <td>
                            <Badge value={n.status} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : state.view === "compare" ? (
                <>
                  <div className="compare-label">ODI view</div>
                  <Graph
                    records={nodeRecords}
                    edges={mappingEdges}
                    expanded={state.expanded}
                    selected={state.selected}
                    onSelect={selectMappingNode}
                    compact
                  />
                  <div className="compare-label">
                    Semantic view · shared selection
                  </div>
                  <Graph
                    records={nodeRecords}
                    edges={mappingEdges}
                    semantic
                    expanded={state.expanded}
                    selected={state.selected}
                    onSelect={selectMappingNode}
                    compact
                  />
                </>
              ) : (
                <Graph
                  records={nodeRecords}
                  edges={mappingEdges}
                  semantic={state.view === "standard"}
                  selected={state.selected}
                  expanded={state.expanded}
                  field={
                    state.inspector === "expression"
                      ? state.expr === "unknown"
                        ? "discount_amount"
                        : "line_amount"
                      : state.selectedField || ""
                  }
                  onSelect={selectMappingNode}
                />
              )}
            </div>
            <div className="graph-legend">
              <span>
                <i className="legend-line" />
                Data dependency
              </span>
              <span>
                <i className="status-dot warn" />
                Partial interpretation
              </span>
              <span>5 components · 4 connections · fixture</span>
            </div>
            <div className="bottom-summary">
              <Icon name="warning" />
              <div>
                <strong>One calculation needs a closer look</strong>
                <p>
                  The discount function is external. Its input is visible; its
                  behavior remains unknown.
                </p>
              </div>
              <Button
                onClick={() =>
                  patch({
                    selected: "calculate",
                    inspector: "expression",
                    expr: "unknown",
                  })
                }
              >
                Inspect
              </Button>
            </div>
          </div>
          {Inspector()}
        </div>
      </>
    );
  }

  return (
    <>
      <div
        className={"app-shell " + (sidebar ? "mobile-open" : "")}
        ref={shellRef}
      >
        <aside className="sidebar">
          <a
            className="brand"
            href="#"
            onClick={(e) => {
              e.preventDefault();
              navigate("overview");
            }}
          >
            <span className="brand-mark">
              <Icon name="mapping" size={24} />
            </span>
            <span>
              odiapi<small>Repository intelligence</small>
            </span>
          </a>
          <div className="workspace-label">Workspace</div>
          <button
            className="workspace-picker"
            onClick={() =>
              notify(
                "Commerce is the only synthetic workspace in this preview.",
              )
            }
          >
            <span className="workspace-avatar">C</span>
            <span>
              Commerce<small>Synthetic repository</small>
            </span>
            <Icon name="chevron" size={14} />
          </button>
          <nav aria-label="Main navigation">
            {navs.map(([p, label]) => (
              <button
                key={p}
                className={state.page === p ? "active" : ""}
                onClick={() => navigate(p)}
              >
                <Icon name={p} />
                <span>{label}</span>
                {p === "quality" && <span className="nav-count">3</span>}
              </button>
            ))}
          </nav>
          <div className="sidebar-bottom">
            <button
              className={state.page === "artifacts" ? "active" : ""}
              onClick={() => navigate("artifacts")}
            >
              <Icon name="file" />
              Artifacts & source
            </button>
            <button
              className={state.page === "help" ? "active" : ""}
              onClick={() => navigate("help")}
            >
              <Icon name="help" />
              Help & product tour
            </button>
            <div className="design-version">
              <span className="status-dot good" />
              Design preview <span>v1</span>
            </div>
          </div>
        </aside>
        <div className="main-shell">
          <header className="topbar">
            <button
              className="icon-button mobile-menu"
              aria-label="Open navigation"
              onClick={() => setSidebar(!sidebar)}
            >
              <Icon name="explorer" />
            </button>
            <span className="topbar-path">
              Commerce <Icon name="chevron" size={13} />{" "}
              {state.page === "artifacts"
                ? "Artifacts"
                : navs.find((x) => x[0] === state.page)?.[1] || "Help"}
            </span>
            <div className="topbar-actions">
              <span className="demo-badge">Demo data</span>
              <span className="snapshot-label">
                <Icon name="clock" size={14} />
                Fixture snapshot
              </span>
              <button
                className="tour-launch button-primary"
                ref={startRef}
                onClick={() => startTour()}
              >
                <Icon name="play" size={15} />
                Product tour
              </button>
            </div>
          </header>
          <div className="preview-strip">
            <Icon name="quality" size={14} />
            <span>
              Design review · All names and relationships are invented. This
              preview never connects to your repository.
            </span>
          </div>
          <main id="main-content">
            {welcome && !tour && state.page === "overview" && (
              <div className="welcome-banner">
                <div>
                  <strong>A guided look at your future workspace</strong>
                  <span>
                    Explore freely, or take the numbered tour and leave feedback
                    at each step.
                  </span>
                </div>
                <Button onClick={() => startTour()}>Take the tour</Button>
                <button
                  className="icon-button"
                  aria-label="Dismiss tour invitation"
                  onClick={() => {
                    setWelcome(false);
                    saveStore("odiapi-demo:invitation-dismissed", true);
                  }}
                >
                  <Icon name="close" size={16} />
                </button>
              </div>
            )}

            {state.page === "overview" && (
              <section data-tour-id="overview">
                <div className="page-heading">
                  <div>
                    <div className="breadcrumb">Workspace overview</div>
                    <h1>
                      Understand the flow.
                      <br />
                      <span className="heading-muted">
                        See the evidence behind it.
                      </span>
                    </h1>
                    <p>
                      Your starting point for exploring ODI logic, dependencies
                      and uncertainty.
                    </p>
                  </div>
                  <span className="workspace-monogram">
                    <Icon name="lineage" size={48} />
                  </span>
                </div>
                <div className="overview-stats">
                  <div>
                    <strong>3</strong>
                    <span>Mappings</span>
                  </div>
                  <div>
                    <strong>3</strong>
                    <span>Datastores</span>
                  </div>
                  <div>
                    <strong>1</strong>
                    <span>Workflow</span>
                  </div>
                  <div>
                    <strong>3</strong>
                    <span>Review items</span>
                  </div>
                  <div>
                    <Badge value="Synthetic workspace" />
                  </div>
                </div>
                <div className="overview-grid">
                  <section className="surface">
                    <div className="section-header">
                      <h2>Start with a mapping</h2>
                      <button
                        className="text-button"
                        onClick={() => navigate("explorer")}
                      >
                        Browse all objects <Icon name="arrow" size={14} />
                      </button>
                    </div>
                    {objects
                      .filter((x) => x.kind === "Mapping")
                      .map((o, i) => (
                        <button
                          className="object-row"
                          key={o.id}
                          onClick={() => {
                            if (i === 0) navigate("mapping");
                            else {
                              setQuery(o.name);
                              navigate("explorer");
                            }
                          }}
                        >
                          <span
                            className={"object-icon " + (i === 0 ? "teal" : "")}
                          >
                            <Icon name="mapping" />
                          </span>
                          <span>
                            <strong>{o.name}</strong>
                            <small>{o.path}</small>
                          </span>
                          <Badge value={o.status} />
                          <Icon name="chevron" size={16} />
                        </button>
                      ))}
                    <div className="journey-note">
                      One mapping, two connected perspectives: ODI structure and
                      explicit processing logic.
                    </div>
                  </section>
                  <section className="surface review-surface">
                    <div className="section-header">
                      <h2>Where to look closer</h2>
                      <Badge value="3 items" />
                    </div>
                    {[
                      [
                        "Unbound discount reference",
                        "Build order totals",
                        "mapping",
                      ],
                      [
                        "External procedure body",
                        "Refresh reporting cache",
                        "artifacts",
                      ],
                      [
                        "Scenario freshness unknown",
                        "COMMERCE_LOAD v003",
                        "artifacts",
                      ],
                    ].map(([title, subtitle, p]) => (
                      <button
                        className="review-row"
                        key={title}
                        onClick={() => {
                          navigate(p);
                          if (p === "mapping")
                            patch({ inspector: "expression", expr: "unknown" });
                        }}
                      >
                        <Icon name="warning" size={18} />
                        <span>
                          <strong>{title}</strong>
                          <small>{subtitle}</small>
                        </span>
                        <Icon name="chevron" size={14} />
                      </button>
                    ))}
                    <p className="muted small">
                      A review item explains a limit. It does not mean the ODI
                      job failed.
                    </p>
                  </section>
                </div>
                <section
                  className="surface snapshot-surface"
                  data-tour-id="snapshot-info"
                >
                  <div>
                    <Icon name="clock" size={22} />
                    <div>
                      <h2>One snapshot across every view</h2>
                      <p>
                        {demoProvider.snapshot} · 15 Oct 2026 · Invented fixture
                      </p>
                    </div>
                  </div>
                  <Badge
                    value={
                      snapshot === "failed"
                        ? "Refresh failed"
                        : snapshot === "stale"
                          ? "Stale"
                          : "Current"
                    }
                  />
                  <Button
                    icon="refresh"
                    onClick={() => {
                      setSnapshot(snapshot === "failed" ? "current" : "failed");
                      notify(
                        snapshot === "failed"
                          ? "Fixture restored. All views use the same snapshot."
                          : "Simulated refresh failure. The last good snapshot remains available.",
                      );
                    }}
                  >
                    {snapshot === "failed"
                      ? "Restore fixture"
                      : "Simulate refresh failure"}
                  </Button>
                </section>
                {snapshot === "failed" && (
                  <div className="warning-banner" role="alert">
                    Refresh failed in this simulation. Continue using the last
                    good snapshot; no repository was contacted.
                  </div>
                )}
              </section>
            )}

            {state.page === "explorer" && (
              <>
                <div className="page-heading">
                  <div>
                    <div className="breadcrumb">Repository navigation</div>
                    <h1>Find your starting point</h1>
                    <p>
                      Browse ODI organization or search across object types.
                    </p>
                  </div>
                  <Badge value={`${objects.length} fixture objects`} />
                </div>
                <div className="explorer-layout">
                  <aside className="surface hierarchy">
                    <h3>ODI organization</h3>
                    <details open>
                      <summary>Commerce</summary>
                      <details open>
                        <summary>Transform</summary>
                        <button
                          className="tree-link"
                          onClick={() => navigate("mapping")}
                        >
                          <Icon name="mapping" size={15} />
                          Build order totals
                        </button>
                      </details>
                      <details open>
                        <summary>Source model</summary>
                        {["Orders", "Customers"].map((x) => (
                          <button
                            className="tree-link"
                            key={x}
                            onClick={() => {
                              setQuery(x);
                              setKindFilter("Datastore");
                            }}
                          >
                            <Icon name="database" size={15} />
                            {x}
                          </button>
                        ))}
                      </details>
                      <details>
                        <summary>Orchestration</summary>
                        <button
                          className="tree-link"
                          onClick={() => navigate("workflows")}
                        >
                          Nightly commerce
                        </button>
                      </details>
                      <details>
                        <summary>Generated artifacts</summary>
                        <button
                          className="tree-link"
                          onClick={() => {
                            navigate("artifacts");
                            setArtifact("scenario");
                          }}
                        >
                          COMMERCE_LOAD v003
                        </button>
                      </details>
                    </details>
                  </aside>
                  <section className="surface object-results">
                    <div className="search-row" data-tour-id="object-search">
                      <label className="search-field">
                        <Icon name="search" />
                        <input
                          aria-label="Search objects"
                          placeholder="Search mappings, tables, workflows…"
                          value={query}
                          onChange={(e) => setQuery(e.target.value)}
                        />
                        {query && (
                          <button
                            className="icon-button"
                            aria-label="Clear search"
                            onClick={() => setQuery("")}
                          >
                            <Icon name="close" size={14} />
                          </button>
                        )}
                      </label>
                      <select
                        aria-label="Object type"
                        value={kindFilter}
                        onChange={(e) => setKindFilter(e.target.value)}
                      >
                        {[
                          "All objects",
                          ...new Set(objects.map((o) => o.kind)),
                        ].map((x) => (
                          <option key={x}>{x}</option>
                        ))}
                      </select>
                    </div>
                    <div className="results-count">
                      {results.length} results · Synthetic repository
                    </div>
                    <table>
                      <thead>
                        <tr>
                          <th>Object</th>
                          <th>Type</th>
                          <th>Interpretation</th>
                          <th />
                        </tr>
                      </thead>
                      <tbody>
                        {results.map((o) => (
                          <tr key={o.id}>
                            <td>
                              <strong>{o.name}</strong>
                              <small>{o.path}</small>
                            </td>
                            <td>{o.kind}</td>
                            <td>
                              <Badge value={o.status} />
                            </td>
                            <td>
                              <button
                                className="text-button"
                                onClick={() => {
                                  if (o.id === "orders-map")
                                    navigate("mapping");
                                  else if (o.kind === "Datastore")
                                    navigate("lineage");
                                  else if (
                                    ["Package", "Load plan"].includes(o.kind)
                                  )
                                    navigate("workflows");
                                  else {
                                    setArtifact(
                                      o.id === "scenario"
                                        ? "scenario"
                                        : o.id === "function"
                                          ? "function"
                                          : o.id === "variable"
                                            ? "variable"
                                            : o.id === "km"
                                              ? "km"
                                              : o.id === "daily-map" ||
                                                  o.id === "legacy-map"
                                                ? o.id
                                                : "procedure",
                                    );
                                    navigate("artifacts");
                                  }
                                }}
                              >
                                Inspect <Icon name="chevron" size={14} />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {!results.length && (
                      <div className="empty">
                        <Icon name="search" size={28} />
                        <h3>No matching objects</h3>
                        <p>Try a different name or change the object type.</p>
                        <Button
                          onClick={() => {
                            setQuery("");
                            setKindFilter("All objects");
                          }}
                        >
                          Reset search
                        </Button>
                      </div>
                    )}
                  </section>
                </div>
              </>
            )}
            {state.page === "mapping" && Mapping()}

            {state.page === "lineage" && (
              <>
                <div className="page-heading">
                  <div>
                    <div className="breadcrumb">Dependencies / Orders</div>
                    <h1>Follow the data</h1>
                    <p>
                      Explore known data dependencies, then inspect their
                      possible downstream impact.
                    </p>
                  </div>
                  <Badge value="Design-time lineage" />
                </div>
                <section className="surface">
                  <div
                    className="lineage-toolbar"
                    data-tour-id="lineage-controls"
                  >
                    <label>
                      Direction
                      <select
                        aria-label="Lineage direction"
                        value={state.lineageDirection || "downstream"}
                        onChange={(e) =>
                          patch({ lineageDirection: e.target.value })
                        }
                      >
                        <option value="downstream">Downstream</option>
                        <option value="upstream">
                          Upstream of Order facts
                        </option>
                      </select>
                    </label>
                    <label>
                      Depth
                      <select
                        aria-label="Lineage depth"
                        value={state.depth || "3"}
                        onChange={(e) => patch({ depth: e.target.value })}
                      >
                        <option value="1">1 hop</option>
                        <option value="2">2 hops</option>
                        <option value="3">3 hops</option>
                      </select>
                    </label>
                    <Button
                      onClick={() => patch({ expanded: !state.expanded })}
                    >
                      {state.expanded ? "Collapse columns" : "Expand columns"}
                    </Button>
                    <Button onClick={() => patch({ impact: !state.impact })}>
                      {state.impact ? "Hide impact" : "Show potential impact"}
                    </Button>
                    <button
                      className="text-button"
                      onClick={() =>
                        patch({
                          graphMode:
                            state.graphMode === "graph" ? "table" : "graph",
                        })
                      }
                    >
                      {state.graphMode === "graph"
                        ? "Table view"
                        : "Graph view"}
                    </button>
                  </div>
                  <div className="lineage-canvas">
                    {state.graphMode === "table" ? (
                      <table>
                        <thead>
                          <tr>
                            <th>Source</th>
                            <th>Target</th>
                            <th>Meaning</th>
                          </tr>
                        </thead>
                        <tbody>
                          {subgraph.edges.map((e) => (
                            <tr key={e.id}>
                              <td>{e.source}</td>
                              <td>{e.target}</td>
                              <td>Direct data dependency</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    ) : (
                      <Graph
                        records={subgraph.records}
                        edges={subgraph.edges}
                        expanded={state.expanded}
                        selected={selectedLineage.id}
                        field={state.lineageField || ""}
                        onSelect={(id, field) => {
                          patch({
                            lineageSelected: id,
                            lineageField: field || "",
                            impact: true,
                          });
                        }}
                      />
                    )}
                  </div>
                  <div className="graph-legend">
                    <span>
                      <i className="legend-line" />
                      Known dependency
                    </span>
                    <span>
                      Bounded subgraph · {subgraph.records.length} datasets
                    </span>
                    <span>Column cards can be collapsed</span>
                  </div>
                </section>
                <section
                  className="surface impact-panel"
                  data-tour-id="impact-panel"
                >
                  <div className="section-header">
                    <h2>Potential impact</h2>
                    <Badge value="Coverage partial" />
                  </div>
                  <p>
                    Changing{" "}
                    <strong>
                      {selectedLineage.native}
                      {state.lineageField ? ` · ${state.lineageField}` : ""}
                    </strong>{" "}
                    may affect these downstream objects. External consumers and
                    unknown behavior may add further effects.
                  </p>
                  {state.impact ? (
                    <div className="impact-list">
                      {impactedRecords.map((record, i) => (
                        <div key={record.id}>
                          <span className="impact-hop">{i + 1}</span>
                          {record.native} ·{" "}
                          {record.fields.includes("line_amount")
                            ? "line_amount"
                            : record.fields.includes("revenue")
                              ? "revenue"
                              : "dataset"}
                          <Badge
                            value={
                              record.id === "report" ? "Unreviewed" : "Partial"
                            }
                          />
                        </div>
                      ))}
                      {!impactedRecords.length && (
                        <p>
                          No further downstream objects are known in this
                          fixture.
                        </p>
                      )}
                    </div>
                  ) : (
                    <Button onClick={() => patch({ impact: true })}>
                      Inspect downstream objects
                    </Button>
                  )}
                  <p className="muted small">
                    This is design dependency, not proof that a particular
                    execution or business result changes.
                  </p>
                </section>
              </>
            )}

            {state.page === "workflows" && (
              <>
                <div className="page-heading">
                  <div>
                    <div className="breadcrumb">Commerce / Orchestration</div>
                    <h1>Nightly commerce</h1>
                    <p>
                      Understand execution order, invocations and the failure
                      path.
                    </p>
                  </div>
                  <Badge value="Control flow" />
                </div>
                <div className="workbench">
                  <section className="surface workbench-main">
                    <div className="view-toolbar">
                      <div className="segmented">
                        <button
                          aria-pressed={state.workflowView !== "loadplan"}
                          onClick={() => patch({ workflowView: "package" })}
                        >
                          Package
                        </button>
                        <button
                          aria-pressed={state.workflowView === "loadplan"}
                          onClick={() => patch({ workflowView: "loadplan" })}
                        >
                          Load plan
                        </button>
                      </div>
                      <span className="muted small">
                        Design · no actual run
                      </span>
                    </div>
                    <div
                      className="workflow-canvas"
                      data-tour-id="workflow-canvas"
                    >
                      {state.workflowView === "loadplan" ? (
                        <div className="loadplan">
                          <div className="plan-step">
                            Commerce load plan <Badge value="Sequential" />
                          </div>
                          <div className="plan-branch">
                            <div className="plan-step">
                              Ingest sources <Badge value="Parallel" />
                            </div>
                            <div className="plan-leaves">
                              <span>Load Orders</span>
                              <span>Load Customers</span>
                            </div>
                            <button
                              className="plan-step"
                              onClick={() => navigate("mapping")}
                            >
                              Build order totals <Icon name="arrow" size={15} />
                            </button>
                          </div>
                        </div>
                      ) : (
                        <Graph
                          records={workflowRecords}
                          edges={workflowEdges}
                          expanded={false}
                          selected={state.workflowSelected || "load"}
                          onSelect={(id) => patch({ workflowSelected: id })}
                        />
                      )}
                    </div>
                    <div className="graph-legend">
                      <span>
                        <i className="legend-line" />
                        Success / sequencing
                      </span>
                      <span>
                        <i className="legend-line failure" />
                        Failure branch
                      </span>
                      <span>Control flow is separate from data lineage</span>
                    </div>
                  </section>
                  <aside className="surface workflow-inspector">
                    <div className="node-kind">Invocation</div>
                    <h2>
                      {workflowRecords.find(
                        (r) => r.id === state.workflowSelected,
                      )?.native || "Build order totals"}
                    </h2>
                    <p>
                      The package invokes a design object. It does not establish
                      which version last ran.
                    </p>
                    <dl className="evidence-list">
                      <dt>Success</dt>
                      <dd>Publish scenario</dd>
                      <dt>Failure</dt>
                      <dd>Notify operator</dd>
                      <dt>Runtime values</dt>
                      <dd>Not captured in this preview</dd>
                    </dl>
                    <Button primary onClick={() => navigate("mapping")}>
                      Open mapping <Icon name="arrow" size={14} />
                    </Button>
                  </aside>
                </div>
              </>
            )}

            {state.page === "artifacts" && (
              <>
                <div className="page-heading">
                  <div>
                    <div className="breadcrumb">
                      Commerce / Artifacts & source
                    </div>
                    <h1>Look beyond the mapping</h1>
                    <p>
                      Inspect stored source and generated artifacts without
                      assuming their behavior.
                    </p>
                  </div>
                </div>
                <div className="artifact-layout">
                  <div className="surface artifact-list">
                    {[
                      ["procedure", "Refresh reporting cache", "Procedure"],
                      ["function", "NORMALIZE_REGION", "Function"],
                      ["variable", "Load date", "Variable"],
                      ["scenario", "COMMERCE_LOAD v003", "Scenario"],
                      ["km", "Load warehouse", "Knowledge module"],
                      ["daily-map", "Daily revenue summary", "Mapping"],
                      ["legacy-map", "Legacy enrichment", "Mapping"],
                    ].map(([id, name, type]) => (
                      <button
                        className={artifact === id ? "active" : ""}
                        onClick={() => setArtifact(id)}
                        key={id}
                      >
                        <Icon name="file" size={17} />
                        <span>
                          <strong>{name}</strong>
                          <small>{type}</small>
                        </span>
                      </button>
                    ))}
                  </div>
                  <section
                    className="surface artifact-panel"
                    data-tour-id="artifact-panel"
                  >
                    <div className="section-header">
                      <h2>
                        {artifact === "scenario"
                          ? "COMMERCE_LOAD v003"
                          : artifact === "function"
                            ? "NORMALIZE_REGION"
                            : artifact === "variable"
                              ? "Load date"
                              : artifact === "km"
                                ? "Load warehouse"
                                : artifact === "daily-map"
                                  ? "Daily revenue summary"
                                  : artifact === "legacy-map"
                                    ? "Legacy enrichment"
                                    : "Refresh reporting cache"}
                      </h2>
                      <Badge
                        value={
                          ["procedure", "legacy-map"].includes(artifact)
                            ? "External"
                            : artifact === "scenario"
                              ? "Unreviewed"
                              : "Known"
                        }
                      />
                    </div>
                    {artifact === "scenario" ? (
                      <>
                        <div className="comparison-strip">
                          <div>
                            <small>Current design</small>
                            <strong>Build order totals</strong>
                          </div>
                          <Icon name="link" />
                          <div>
                            <small>Generated artifact</small>
                            <strong>Scenario v003</strong>
                          </div>
                        </div>
                        <p>
                          This scenario refers to the mapping. Its
                          correspondence to the current design has not been
                          independently established.
                        </p>
                        <dl className="evidence-list">
                          <dt>Generated version</dt>
                          <dd>003 · fixture</dd>
                          <dt>Freshness</dt>
                          <dd>Unknown</dd>
                          <dt>Observed execution</dt>
                          <dd>No runtime evidence</dd>
                        </dl>
                        <Button onClick={() => navigate("mapping")}>
                          Inspect current design
                        </Button>
                      </>
                    ) : artifact === "variable" ? (
                      <>
                        <h3>Declaration</h3>
                        <pre className="expression-code">Load date : DATE</pre>
                        <p>
                          Declared type is available. The runtime value is not
                          fabricated from the default.
                        </p>
                        <Badge value="Runtime value unavailable" />
                      </>
                    ) : artifact === "function" ? (
                      <>
                        <h3>Stored source · synthetic</h3>
                        <pre className="source-code">
                          {
                            "CASE\n  WHEN region IS NULL THEN 'UNKNOWN'\n  ELSE UPPER(region)\nEND"
                          }
                        </pre>
                        <p className="muted">
                          Readable source is preserved. Dialect and external
                          behavior still need evidence.
                        </p>
                      </>
                    ) : artifact === "daily-map" ? (
                      <>
                        <h3>Aggregation example</h3>
                        <pre className="source-code">
                          {
                            "Group by: sales_day\nMeasure: SUM(line_amount) AS revenue"
                          }
                        </pre>
                        <p>
                          This secondary fixture summarizes Order facts. Its
                          dependency can be explored in the Lineage view.
                        </p>
                        <Button onClick={() => navigate("lineage")}>
                          Explore dependencies
                        </Button>
                      </>
                    ) : artifact === "km" ? (
                      <>
                        <h3>Body availability</h3>
                        <Badge value="Unavailable" />
                        <p>
                          A body reference exists, but no readable text is
                          present in this example. Encryption is not inferred
                          from absence.
                        </p>
                      </>
                    ) : (
                      <>
                        <h3>External boundary</h3>
                        <pre className="source-code">
                          {
                            "invoke external cache refresh\nimplementation: not stored in repository"
                          }
                        </pre>
                        <div className="warning-banner">
                          The source is outside the repository. The product
                          cannot prove its implementation or side effects.
                        </div>
                        <p>
                          Display the reference and its limitation. Never
                          replace the missing body with an invented
                          implementation.
                        </p>
                      </>
                    )}
                  </section>
                </div>
              </>
            )}

            {state.page === "quality" && (
              <>
                <div className="page-heading">
                  <div>
                    <div className="breadcrumb">Interpretation coverage</div>
                    <h1>Know what you can trust</h1>
                    <p>
                      Read each quality dimension separately. No single green
                      badge explains everything.
                    </p>
                  </div>
                  <Badge value="Fixture assessment" />
                </div>
                <section className="surface" data-tour-id="quality-matrix">
                  <div className="section-header">
                    <h2>Build order totals</h2>
                    <Button
                      onClick={() => {
                        navigate("mapping");
                        patch({ inspector: "quality" });
                      }}
                    >
                      Open inspector
                    </Button>
                  </div>
                  <table>
                    <thead>
                      <tr>
                        <th>Dimension</th>
                        <th>Status</th>
                        <th>What this means</th>
                      </tr>
                    </thead>
                    <tbody>
                      {qualityRows.map(([label, status, description]) => (
                        <tr key={label}>
                          <td>
                            <strong>{label}</strong>
                          </td>
                          <td>
                            <Badge value={status} />
                          </td>
                          <td>{description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
                <section className="surface coverage-summary">
                  <h2>Coverage is an inventory, not a confidence score</h2>
                  <div
                    className="coverage-bar"
                    aria-label="Fixture coverage illustration"
                  >
                    <span className="known" />
                    <span className="partial" />
                    <span className="opaque" />
                  </div>
                  <div className="coverage-labels">
                    <span>Represented: objects remain visible</span>
                    <span>Interpreted: supported meaning</span>
                    <span>Unresolved: reason retained</span>
                  </div>
                  <p>
                    No production coverage percentage is inferred from these
                    synthetic examples.
                  </p>
                </section>
              </>
            )}

            {state.page === "help" && (
              <>
                <div className="page-heading">
                  <div>
                    <div className="breadcrumb">Help & onboarding</div>
                    <h1>A guide, whenever you need it</h1>
                    <p>
                      Tour the synthetic workspace or revisit a specific
                      concept. Playback runs entirely in your browser.
                    </p>
                  </div>
                </div>
                <div className="help-grid">
                  <section className="surface tour-intro">
                    <span className="round-icon">
                      <Icon name="play" size={24} />
                    </span>
                    <h2>The product tour</h2>
                    <p>
                      Sixteen short, numbered stops through ODI structure,
                      semantics, expressions, lineage and evidence.
                    </p>
                    <div className="button-row">
                      <Button primary onClick={() => startTour()}>
                        Start from T01
                      </Button>
                      {resume?.version === TOUR_VERSION && !resume.finished && (
                        <Button
                          onClick={() =>
                            startTour(Math.max(0, Math.min(15, resume.index)))
                          }
                        >
                          Resume{" "}
                          {
                            tourSteps[Math.max(0, Math.min(15, resume.index))]
                              .id
                          }
                        </Button>
                      )}
                    </div>
                    <p className="muted small">
                      Pause anytime. Explore freely. Return with your place
                      preserved.
                    </p>
                  </section>
                  <section className="surface topic-guides">
                    <h2>Short topic guides</h2>
                    {[
                      ["Expressions", [6, 7, 13]],
                      ["Lineage & impact", [8, 9]],
                      ["Two representations", [2, 4, 5]],
                      ["Workflow & artifacts", [11, 12]],
                    ].map(([title, seq]) => (
                      <button
                        key={title}
                        className="topic-button"
                        onClick={() => startTour(seq[0], seq)}
                      >
                        <span>{title}</span>
                        <span>
                          {seq.length} steps <Icon name="arrow" size={14} />
                        </span>
                      </button>
                    ))}
                  </section>
                </div>
                <section
                  className="surface feedback-panel"
                  data-tour-id="feedback-panel"
                >
                  <div className="section-header">
                    <div>
                      <h2>Your design feedback</h2>
                      <p>
                        Use T01–T16 for tour steps and F01–F16 for capabilities.
                        Notes stay in this browser until you export them.
                      </p>
                    </div>
                    <Button
                      icon="note"
                      disabled={!notes.length}
                      onClick={exportNotes}
                    >
                      Export {notes.length} notes
                    </Button>
                  </div>
                  {notes.length ? (
                    notes.map((n, i) => (
                      <div className="saved-note" key={i}>
                        <code>{n.step}</code>
                        <p>{n.text}</p>
                        <button
                          className="icon-button"
                          aria-label={`Remove note ${i + 1}`}
                          onClick={() => {
                            const remaining = notes.filter((_, j) => i !== j);
                            setNotes(remaining);
                            saveStore("odiapi-demo:notes", remaining);
                          }}
                        >
                          <Icon name="close" size={14} />
                        </button>
                      </div>
                    ))
                  ) : (
                    <p className="empty-inline">
                      No notes yet. During the tour, pause and use “Leave a
                      note”.
                    </p>
                  )}
                  <div className="info-note">
                    Preview boundary: this UI shows intended interactions with
                    invented data. Live API integration, account-level tour
                    progress and real-data guides follow design approval.
                  </div>
                </section>
              </>
            )}
          </main>
          <footer className="app-footer">
            <span>
              <span className="status-dot good" />
              Browser-only preview
            </span>
            <span>Read only · Offline assets · Synthetic data</span>
            <button className="text-button" onClick={() => navigate("help")}>
              Design feedback
            </button>
          </footer>
        </div>
      </div>
      {toast && (
        <div className="toast" role="status">
          <Icon name="check" size={18} />
          {toast}
        </div>
      )}
      {tour && (
        <>
          {!tour.exploring && rect && (
            <div
              className="spotlight"
              style={{
                top: Math.max(3, rect.top - 6),
                left: Math.max(3, rect.left - 6),
                width: rect.width + 12,
                height: rect.height + 12,
              }}
              aria-hidden="true"
            />
          )}
          <section
            className={
              "tour-card " +
              (isFa ? "rtl " : "") +
              (tour.exploring ? "tour-docked" : "")
            }
            style={
              !tour.exploring &&
              rect &&
              rect.left > innerWidth / 2 &&
              innerWidth > 900
                ? { right: "auto", left: 230 }
                : undefined
            }
            role="dialog"
            aria-modal={!tour.exploring}
            aria-labelledby="tour-title"
            tabIndex={-1}
            ref={dialogRef}
            dir={isFa ? "rtl" : "ltr"}
          >
            <header className="tour-card-header">
              <span className="tour-id" dir="ltr">
                {step.id} / T16
              </span>
              <span>{say("تور محصول", "Product tour")}</span>
              <button
                className="icon-button"
                aria-label={say("خروج از تور", "Exit tour")}
                onClick={() => exitTour()}
              >
                <Icon name="close" size={17} />
              </button>
            </header>
            <div className="tour-progress" aria-hidden="true">
              <span
                style={{
                  width:
                    ((tour.sequence.indexOf(tour.index) + 1) /
                      tour.sequence.length) *
                      100 +
                    "%",
                }}
              />
            </div>
            <div className="tour-copy">
              <h2 id="tour-title">{step.title[language]}</h2>
              <p>{step.body[language]}</p>
              {targetFailed && (
                <div className="warning-banner" role="alert">
                  {say(
                    "بخش موردنظر پیدا نشد؛ پخش متوقف شد. دوباره تلاش کنید یا مرحله دیگری را انتخاب کنید.",
                    "Target unavailable. Playback paused. Retry or choose another step.",
                  )}
                  <Button onClick={() => setTourRetry((n) => n + 1)}>
                    {say("تلاش دوباره", "Retry step")}
                  </Button>
                </div>
              )}
              {hidden && (
                <small>
                  {say(
                    "پخش در پس‌زمینه متوقف است.",
                    "Playback pauses while this tab is hidden.",
                  )}
                </small>
              )}
            </div>
            <div className="tour-controls">
              <Button
                onClick={() => setTour((t) => ({ ...t, auto: !t.auto }))}
                icon={tour.auto ? "pause" : "play"}
                aria-label={tour.auto ? "Pause tour" : "Play tour"}
              >
                {tour.auto
                  ? say("توقف", "Pause")
                  : say("پخش خودکار", "Autoplay")}
              </Button>
              <select
                aria-label="Tour speed"
                value={delay}
                onChange={(e) => setDelay(Number(e.target.value))}
              >
                <option value="12000">
                  {say("سریع · ۱۲ ثانیه", "Fast · 12 sec")}
                </option>
                <option value="18000">
                  {say("معمولی · ۱۸ ثانیه", "Normal · 18 sec")}
                </option>
                <option value="30000">
                  {say("آرام · ۳۰ ثانیه", "Slow · 30 sec")}
                </option>
              </select>
              <select
                aria-label="Tour language"
                value={language}
                onChange={(e) => {
                  setLanguage(e.target.value);
                  saveStore("odiapi-demo:tour-language", e.target.value);
                }}
              >
                <option value="fa">فارسی</option>
                <option value="en">English</option>
              </select>
            </div>
            <div className="tour-step-picker">
              <label>
                {say("رفتن به مرحله", "Jump to step")}
                <select
                  aria-label="Tour step"
                  value={tour.index}
                  onChange={(e) => {
                    const index = Number(e.target.value);
                    setTour((t) => ({
                      ...t,
                      index,
                      sequence: tourSteps.map((_, i) => i),
                      auto: false,
                    }));
                  }}
                >
                  {tourSteps.map((s, i) => (
                    <option key={s.id} value={i}>
                      {s.id} · {s.title[language]}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <details
              className="tour-note"
              onToggle={(e) => {
                if (e.currentTarget.open)
                  setTour((t) => ({ ...t, auto: false }));
              }}
            >
              <summary>
                {say("ثبت نظر برای این مرحله", "Leave a note for this step")}
              </summary>
              <textarea
                aria-label="Step feedback"
                placeholder={say(
                  `نظر شما برای ${step.id}…`,
                  `Your feedback for ${step.id}…`,
                )}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
              <Button disabled={!note.trim()} onClick={saveNote}>
                {say("ذخیره یادداشت", "Save note")}
              </Button>
              <button className="text-button" onClick={copyStep}>
                {say("کپی پیوند مرحله", "Copy step link")}
              </button>
            </details>
            <div className="tour-navigation">
              <Button
                disabled={tour.sequence.indexOf(tour.index) === 0}
                onClick={() => advance(-1)}
              >
                {say("قبلی", "Previous")}
              </Button>
              <button
                className="text-button"
                onClick={() => {
                  if (tour.exploring) setTourRetry((n) => n + 1);
                  setTour((t) => ({
                    ...t,
                    exploring: !t.exploring,
                    auto: false,
                  }));
                }}
              >
                {tour.exploring
                  ? say("بازگشت به تور", "Return to tour")
                  : say("کاوش آزاد", "Explore freely")}
              </button>
              <Button
                primary
                onClick={() => (nextStep ? advance(1) : exitTour(true))}
              >
                {nextStep
                  ? say("بعدی", "Next")
                  : say("پایان تور", "Finish tour")}
                <Icon name="arrow" size={15} />
              </Button>
            </div>
            <small className="tour-version">
              {TOUR_VERSION} ·{" "}
              {say(
                "داده مصنوعی · بدون مصرف توکن هنگام پخش",
                "Synthetic data · No model calls during playback",
              )}
            </small>
          </section>
        </>
      )}
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
