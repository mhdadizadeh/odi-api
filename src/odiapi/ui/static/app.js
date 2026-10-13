"use strict";
// odiapi UI: plain JavaScript; the graph pane is the vendored React Flow + ELK island (ADR 0028). No external
// resources: production is offline (ADR 0010).
(function () {
  const $ = (id) => document.getElementById(id);
  const state = { key: null, column: null, searchTimer: null };

  async function api(path, options) {
    const res = await fetch(path, Object.assign({ credentials: "same-origin" }, options || {}));
    if (res.status === 401 && path !== "/api/login") { showLogin(); throw new Error("authentication required"); }
    const text = await res.text();
    const body = text ? JSON.parse(text) : {};
    if (!res.ok) { throw new Error(typeof body.detail === "string" ? body.detail : "request failed (" + res.status + ")"); }
    return body;
  }

  function show(view) {
    $("login-view").hidden = view !== "login";
    $("app-view").hidden = view !== "app";
    $("logout").hidden = $("refresh").hidden = $("who").hidden = view !== "app";
  }
  function showLogin() { show("login"); $("status").textContent = ""; }

  async function start() {
    try {
      const s = await api("/api/session");
      $("who").textContent = s.user;
      show("app");
      await loadStatus();
    } catch (e) { showLogin(); }
  }

  async function loadStatus() {
    const s = await api("/api/lineage/status");
    $("status").textContent = s.tables + " tables, " + s.edges + " flows, " + s.mappings + " mappings, snapshot " + s.built_at +
      (s.unresolved_tables ? " | " + s.unresolved_tables + " tables known by name only" : "") +
      (s.opaque_edges ? " | " + s.opaque_edges + " flows without a column trace" : "");
    await search("");
  }

  async function search(q) {
    const data = await api("/api/lineage/tables?limit=100&q=" + encodeURIComponent(q));
    const list = $("results");
    list.textContent = "";
    data.items.forEach((n) => {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = n.key;
      if (!n.resolved) {
        const tag = document.createElement("span");
        tag.className = "tag"; tag.textContent = "  (name only)";
        b.appendChild(tag);
      }
      b.addEventListener("click", () => select(n.key));
      li.appendChild(b);
      list.appendChild(li);
    });
    $("results-hint").textContent = data.items.length ? "" : "No table matches.";
  }

  async function loadColumns(key) {
    const list = $("columns");
    list.textContent = "";
    $("conditions-box").hidden = true;
    try {
      const data = await api("/api/lineage/columns?table=" + encodeURIComponent(key));
      $("columns-title").hidden = false;
      data.items.forEach((c) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = c.name;
        const tag = document.createElement("span");
        tag.className = "tag" + (c.completeness === "opaque" ? " opaque" : "");
        tag.textContent = "  " + (c.completeness || "") + (c.sources || c.targets ? " (" + c.sources + " in, " + c.targets + " out)" : "");
        b.appendChild(tag);
        b.addEventListener("click", () => selectColumn(c.key));
        li.appendChild(b);
        list.appendChild(li);
      });
      if (!data.items.length) { $("columns-title").hidden = !data.resolved; }
      const body = document.querySelector("#conditions tbody");
      body.textContent = "";
      data.conditions.forEach((f) => {
        const tr = document.createElement("tr");
        [f.source, f.subtype, f.mapping_name + " (#" + f.mapping_id + ")", f.rules.join(", ")]
          .forEach((v) => { const td = document.createElement("td"); td.textContent = v; tr.appendChild(td); });
        body.appendChild(tr);
      });
      $("conditions-box").hidden = data.conditions.length === 0;
    } catch (e) { $("columns-title").hidden = true; }
  }

  async function selectColumn(key) {
    state.column = key;
    $("graph-title").textContent = key;
    $("flows-title").textContent = "Column flows";
    const direction = $("direction").value, depth = $("depth").value;
    try {
      const g = await api("/api/lineage/column-graph?key=" + encodeURIComponent(key) + "&direction=" + direction + "&depth=" + depth);
      drawColumns(g);
      $("graph-note").textContent = g.nodes.length + " columns, " + g.edges.length + " flows" +
        (g.truncated ? " (truncated: too many flows, lower the depth)" : "");
    } catch (e) { $("graph-note").textContent = e.message; }
  }

  function drawColumns(g) {
    const nodes = [], tables = new Set();
    g.nodes.forEach((n) => {
      const parent = n.table_key || "(unresolved)";
      if (!tables.has(parent)) { tables.add(parent); nodes.push({ id: "t:" + parent, label: parent, group: true }); }
      nodes.push({ id: n.key, parent: "t:" + parent, label: n.name, full: n.key, resolved: n.resolved,
        root: n.key === g.root, completeness: n.completeness || undefined });
    });
    const edges = g.edges.map((e, i) => ({ id: "c" + i, source: e.source, target: e.target, thick: e.subtype === "identity" }));
    window.OdiGraph.render($("graph"), { nodes: nodes, edges: edges }, {
      direction: "RIGHT", onSelect: (k) => { if (k !== state.column) { selectColumn(k); } } });
    const body = document.querySelector("#edges tbody");
    body.textContent = "";
    document.querySelector("#edges thead").innerHTML = "<tr><th>Source column</th><th>Target column</th><th>Mapping</th><th>Kind</th><th>Rule</th></tr>";
    g.edges.forEach((e) => {
      const tr = document.createElement("tr");
      [e.source, e.target, e.mapping_name + " (#" + e.mapping_id + ")", e.subtype, e.rules.join(", ")]
        .forEach((v) => { const td = document.createElement("td"); td.textContent = v; tr.appendChild(td); });
      body.appendChild(tr);
    });
  }

  async function select(key) {
    state.key = key;
    state.column = null;
    $("flows-title").textContent = "Flows";
    document.querySelector("#edges thead").innerHTML =
      "<tr><th>Source</th><th>Target</th><th>Mapping</th><th>Through</th><th>Confidence</th></tr>";
    loadColumns(key);
    $("graph-title").textContent = key;
    const direction = $("direction").value, depth = $("depth").value;
    try {
      const g = await api("/api/lineage/graph?key=" + encodeURIComponent(key) + "&direction=" + direction + "&depth=" + depth);
      draw(g);
      $("graph-note").textContent = g.nodes.length + " tables, " + g.edges.length + " flows" +
        (g.truncated ? " (truncated: too many flows, lower the depth)" : "");
    } catch (e) { $("graph-note").textContent = e.message; }
  }

  function draw(g) {
    const nodes = g.nodes.map((n) => ({ id: n.key, label: n.name, full: n.key, resolved: n.resolved,
      root: n.key === g.root }));
    const edges = g.edges.map((e, i) => ({ id: "e" + i, source: e.source, target: e.target,
      dashed: e.confidence !== "resolved" }));
    window.OdiGraph.render($("graph"), { nodes: nodes, edges: edges }, {
      direction: "RIGHT", onSelect: (k) => { if (k !== state.key) { select(k); } } });

    const body = document.querySelector("#edges tbody");
    body.textContent = "";
    g.edges.forEach((e) => {
      const tr = document.createElement("tr");
      [e.source, e.target, e.mapping_name + " (#" + e.mapping_id + ")", (e.via || []).join(" > ") || "-", e.confidence]
        .forEach((v) => { const td = document.createElement("td"); td.textContent = v; tr.appendChild(td); });
      body.appendChild(tr);
    });
  }

  $("login-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    $("login-error").textContent = "";
    try {
      await api("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: $("username").value, password: $("password").value }) });
      $("password").value = "";
      await start();
    } catch (e) { $("login-error").textContent = e.message; }
  });
  $("logout").addEventListener("click", async () => {
    try { await api("/api/logout", { method: "POST" }); } catch (e) { /* already signed out */ }
    window.OdiGraph.destroy($("graph"));
    showLogin();
  });
  $("refresh").addEventListener("click", async () => {
    $("status").textContent = "Refreshing...";
    try { await api("/api/lineage/refresh", { method: "POST" }); model.snapshot = null; await loadStatus(); if (state.key) { select(state.key); } }
    catch (e) { $("status").textContent = e.message; }
  });
  $("search").addEventListener("input", (ev) => {
    clearTimeout(state.searchTimer);
    const q = ev.target.value;
    state.searchTimer = setTimeout(() => search(q).catch(() => {}), 250);
  });
  ["direction", "depth"].forEach((id) => $(id).addEventListener("change", () => {
    if (state.column) { selectColumn(state.column); } else if (state.key) { select(state.key); }
  }));


  // -- model view: operations, expressions, evidence from /api/model (ADR 0025) --------------------------------
  const model = { snapshot: null, mapping: null, cursor: null, q: "", timer: null };

  function cell(tr, value) { const td = document.createElement("td"); td.textContent = value; tr.appendChild(td); }

  function setTab(name) {
    $("model-layout").hidden = name !== "model";
    $("workflow-layout").hidden = name !== "workflow";
    $("lineage-layout").hidden = name !== "lineage";
    ["lineage", "model", "workflow"].forEach((t) => $("tab-" + t).setAttribute("aria-pressed", String(t === name)));
    if (name !== "lineage" && model.snapshot === null) {
      loadModel().then(() => { if (name === "workflow") { return loadWorkflow(); } })
        .catch((e) => showModelError(e));
    } else if (name === "workflow") { loadWorkflow().catch((e) => showModelError(e)); }
  }

  // A snapshot that is no longer retained is not an error to hide: say so and start again from the current one.
  function showModelError(e) {
    const stale = /no longer available/.test(e.message);
    $("model-note").textContent = stale ? "The snapshot changed on the server; reloading the current one." : e.message;
    $("workflow-note").textContent = $("model-note").textContent;
    if (stale) { model.snapshot = null; loadModel().catch(() => {}); }
  }

  async function loadModel() {
    const s = await api("/api/model/snapshot");
    model.snapshot = s.info.snapshot_id;
    const ctx = await api("/api/model/contexts?snapshot=" + encodeURIComponent(model.snapshot));
    const sel = $("context");
    sel.textContent = "";
    const none = document.createElement("option");
    none.value = ""; none.textContent = ctx.default ? "(default: " + ctx.default + ")" : "(none selected)";
    sel.appendChild(none);
    ctx.items.forEach((c) => {
      const o = document.createElement("option"); o.value = c.code; o.textContent = c.code; sel.appendChild(o);
    });
    $("model-snapshot").textContent = "snapshot " + s.info.snapshot_id + " (" + s.info.consistency + ")";
    await loadMappings(true);
  }

  async function loadMappings(reset) {
    if (reset) { model.cursor = null; $("mappings").textContent = ""; }
    const params = new URLSearchParams({ snapshot: model.snapshot, limit: "50", q: model.q });
    if (model.cursor) { params.set("cursor", model.cursor); }
    const data = await api("/api/model/mappings?" + params.toString());
    data.items.forEach((m) => {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = m.name + " (" + m.operations + ")";
      b.addEventListener("click", () => openMapping(m.id, m.name));
      li.appendChild(b);
      $("mappings").appendChild(li);
    });
    model.cursor = data.next_cursor;
    $("mappings-more").hidden = !data.next_cursor;
  }

  async function openMapping(id, name) {
    model.mapping = id;
    $("model-title").textContent = name;
    $("operation-detail").hidden = true;
    $("expression-detail").hidden = true;
    const g = await api("/api/model/graph?snapshot=" + encodeURIComponent(model.snapshot) + "&mapping=" + id);
    model.graph = g;
    drawOperations(null);
    $("model-note").textContent = g.nodes.length + " operations, " + g.edges.length + " connections" +
      (g.truncated ? " (truncated: " + g.hidden_nodes + " operations not shown)" : "");
    const body = document.querySelector("#operations tbody");
    body.textContent = "";
    g.nodes.forEach((n) => {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      const b = document.createElement("button");
      b.type = "button"; b.textContent = n.label;
      b.addEventListener("click", () => openOperation(n.id));
      td.appendChild(b); tr.appendChild(td);
      const kind = /\(([^)]*)\)$/.exec(n.label);
      cell(tr, kind ? kind[1] : "");
      cell(tr, String(g.edges.filter((e) => e.target === n.id).length));
      cell(tr, (n.quality && n.quality.states && n.quality.states.semantic_coverage) || "unknown");
      body.appendChild(tr);
    });
  }

  function drawOperations(highlight) {
    const g = model.graph;
    const nodes = g.nodes.map((n) => {
      const q = (n.quality && n.quality.states) || {};
      const cov = q.semantic_coverage;
      return { id: n.id, label: n.label, full: n.id, resolved: cov !== "unsupported", root: n.id === highlight,
        completeness: cov === "known" ? undefined : cov === "unsupported" ? "opaque" : "partial" };
    });
    const edges = g.edges.map((e) => ({ id: e.id, source: e.source, target: e.target }));
    window.OdiGraph.render($("model-graph"), { nodes: nodes, edges: edges }, {
      direction: "RIGHT", onSelect: (k) => openOperation(k).catch((e) => showModelError(e)) });
  }

  async function showPhysical(datastoreId) {
    const el = $("operation-physical");
    el.textContent = "";
    if (datastoreId === null || datastoreId === undefined) { return; }
    const params = new URLSearchParams({ snapshot: model.snapshot, table_id: String(datastoreId) });
    if ($("context").value) { params.set("context", $("context").value); }
    const p = await api("/api/model/physical?" + params.toString());
    const b = p.binding;
    el.textContent = b.namespace
      ? "Physical (context " + (p.context || "-") + ", " + p.context_source + "): " + b.namespace + " / " +
        (b.catalog ? b.catalog + "." : "") + (b.schema ? b.schema + "." : "") + b.table
      : "Physical: not resolved in context " + (p.context || "(none)") + " (" + b.quality.reasons.join(", ") + ")";
  }

  async function loadWorkflow() {
    const inv = await api("/api/model/inventory?snapshot=" + encodeURIComponent(model.snapshot));
    const body = document.querySelector("#inventory tbody");
    body.textContent = "";
    Object.keys(inv.kinds).sort().forEach((k) => {
      const v = inv.kinds[k];
      const tr = document.createElement("tr");
      cell(tr, k); cell(tr, String(v.represented)); cell(tr, String(v.interpreted)); cell(tr, String(v.opaque));
      body.appendChild(tr);
    });
    const list = $("packages");
    list.textContent = "";
    const pk = await api("/api/model/packages?snapshot=" + encodeURIComponent(model.snapshot));
    pk.items.forEach((p) => {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button"; b.textContent = p.name + " (" + p.steps + " steps)";
      b.addEventListener("click", () => openPackage(p.id, p.name).catch((e) => showModelError(e)));
      li.appendChild(b); list.appendChild(li);
    });
    $("workflow-note").textContent = pk.total ? "" : "No packages in this snapshot.";
  }

  async function openPackage(id, name) {
    const d = await api("/api/model/workflow?snapshot=" + encodeURIComponent(model.snapshot) + "&package=" + id);
    $("workflow-title").textContent = name;
    const nodes = d.graph.nodes.map((n) => ({ id: n.id, label: n.label, full: n.id, resolved: true }));
    const edges = d.graph.edges.map((e) => ({ id: e.id, source: e.source, target: e.target,
      dashed: e.label === "failure" }));
    window.OdiGraph.render($("workflow-graph"), { nodes: nodes, edges: edges }, { direction: "RIGHT" });
    $("workflow-note").textContent = d.steps.length + " steps; control flow only (dashed edges are failure paths)" +
      (d.graph.truncated ? "; truncated" : "");
    const body = document.querySelector("#steps tbody");
    body.textContent = "";
    d.steps.forEach((s) => {
      const tr = document.createElement("tr");
      cell(tr, s.id); cell(tr, s.raw_type); cell(tr, s.on_success || "-"); cell(tr, s.on_failure || "-");
      cell(tr, s.invokes || "-");
      cell(tr, s.quality.reasons.length ? s.quality.reasons.join(", ") : "ok");
      body.appendChild(tr);
    });
  }

  async function openOperation(id) {
    const d = await api("/api/model/operations?snapshot=" + encodeURIComponent(model.snapshot) + "&id=" + encodeURIComponent(id));
    const op = d.operation;
    $("operation-detail").hidden = false;
    $("expression-detail").hidden = true;
    $("operation-title").textContent = d.label + " (" + op.kind + ")" + (op.write_intent ? " - " + op.write_intent : "");
    const body = document.querySelector("#quality tbody");
    body.textContent = "";
    Object.keys(op.quality.states).sort().forEach((k) => {
      const tr = document.createElement("tr"); cell(tr, k); cell(tr, op.quality.states[k]); body.appendChild(tr);
    });
    $("operation-reasons").textContent = op.quality.reasons.length ? "Reasons: " + op.quality.reasons.join(", ") : "No reasons recorded.";
    const fill = (listId, ids) => {
      const ul = $(listId);
      ul.textContent = "";
      ids.forEach((eid) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button"; b.textContent = eid;
        b.addEventListener("click", () => openExpression(eid));
        li.appendChild(b); ul.appendChild(li);
      });
    };
    fill("operation-fields", op.field_expressions);
    fill("operation-predicates", op.predicates.concat(op.grouping, op.ordering));
    const extra = [];
    if (op.unsupported.length) { extra.push("Not interpreted: " + op.unsupported.join(", ")); }
    if (op.parameters.length) { extra.push("Parameters: " + op.parameters.map((p) => p[0] + "=" + p[1]).join(", ")); }
    if (op.inputs.length) { extra.push("Inputs (in order): " + op.inputs.join(", ")); }
    $("operation-extra").textContent = extra.join(" | ");
    showPhysical(d.datastore_id).catch(() => { $("operation-physical").textContent = ""; });
    model.operation = id;
  }

  function treeNode(n) {
    const li = document.createElement("li");
    let text = n.kind;
    if (n.value !== null && n.value !== undefined) { text += " " + n.value; }
    if (n.kind === "unsupported" && n.raw) { text += " [" + n.raw + "]"; }
    if (n.binding) { text += "  -> " + n.binding; }
    li.textContent = text;
    if (n.children && n.children.length) {
      const ul = document.createElement("ul");
      n.children.forEach((c) => ul.appendChild(treeNode(c)));
      li.appendChild(ul);
    }
    return li;
  }

  async function openExpression(id) {
    const d = await api("/api/model/expressions?snapshot=" + encodeURIComponent(model.snapshot) + "&id=" + encodeURIComponent(id));
    const e = d.expression;
    if (d.operation_id && model.graph) { drawOperations(d.operation_id); }     // cross-highlight the owner
    $("expression-detail").hidden = false;
    $("expression-meta").textContent = e.id + " | text " + e.raw_state + " | owner " + e.owner + " | scope " + e.scope +
      (e.branch ? " | branch " + e.branch : "");
    $("expression-raw").textContent = e.raw === null ? "(no source text: " + e.raw_state + ")" : e.raw;
    const ul = $("expression-tree");
    ul.textContent = "";
    if (e.tree) { ul.appendChild(treeNode(e.tree)); }
    const q = Object.keys(e.quality.states).sort().map((k) => k + ": " + e.quality.states[k]).join(", ");
    $("expression-quality").textContent = q + (e.quality.reasons.length ? " | reasons: " + e.quality.reasons.join(", ") : "") +
      (e.dialect_evidence.length ? " | parsed identically by " + e.dialect_evidence.join(", ") : "") +
      (e.inferred_type ? " | inferred type " + e.inferred_type : "");
  }

  $("tab-lineage").addEventListener("click", () => setTab("lineage"));
  $("tab-model").addEventListener("click", () => setTab("model"));
  $("tab-workflow").addEventListener("click", () => setTab("workflow"));
  $("context").addEventListener("change", () => { if (model.operation) { openOperation(model.operation).catch(() => {}); } });
  $("mappings-more").addEventListener("click", () => loadMappings(false).catch(() => {}));
  $("mapping-search").addEventListener("input", (ev) => {
    clearTimeout(model.timer);
    model.q = ev.target.value;
    model.timer = setTimeout(() => { if (model.snapshot) { loadMappings(true).catch(() => {}); } }, 250);
  });

  start();
})();
