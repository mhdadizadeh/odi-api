import React, {useState} from 'react';
import {createApiProvider, takeClientDelta} from './provider.js';
import {Button, useRead} from './common.jsx';

/** Guided check and problem reports (ADR 0042). The check reads the repository through the same read-only API as every
 *  page, measures how long it takes and what the screen showed, and sends only numbers and fixed words to this server.
 *  No name, text or query is stored or sent. */
const api = createApiProvider();
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const TIMEOUT = 30000;
export const STEP_LABELS = {
  api_overview: 'Overview data', api_atlas_structure: 'Atlas: top level', api_atlas_workflow: 'Atlas: workflow top level',
  api_atlas_largest_folder: 'Atlas: open the largest branch', api_atlas_largest_mapping: 'Atlas: open the largest mapping',
  api_mapping_graph: 'Mapping graph data', api_atlas_flows: 'Atlas: dataflow links', api_quality: 'Quality by mapping',
  api_search: 'Atlas: search', ui_atlas_render: 'Screen: Atlas drawn', ui_atlas_expand: 'Screen: a container opened',
  ui_atlas_workflow_render: 'Screen: workflow lens drawn', ui_atlas_dataflow_render: 'Screen: dataflow lens drawn',
  ui_quality_render: 'Screen: Quality table', ui_mapping_render: 'Screen: largest mapping drawn'};
export const CATEGORY_LABELS = {order_differs: 'The order differs', name_incomplete: 'A name is incomplete',
  value_differs: 'A value differs', missing_in_odiapi: 'Missing here, present in ODI Studio',
  missing_in_studio: 'Present here, missing in ODI Studio', unreadable: 'Unreadable', too_slow: 'Too slow',
  display_problem: 'The screen is wrong or confusing', other: 'Other'};
const browserOf = () => {
  const ua = navigator.userAgent || '';
  if (/Edg\//.test(ua)) return 'edge';
  if (/Firefox\//.test(ua)) return 'firefox';
  if (/Chrome\//.test(ua)) return 'chrome';
  if (/Safari\//.test(ua)) return 'safari';
  return 'other';
};
const nodes = () => document.querySelectorAll('main .react-flow__node').length;
async function waitFor(condition, timeout = TIMEOUT) {
  const started = performance.now();
  while (performance.now() - started < timeout) {
    if (condition()) return Math.round(performance.now() - started);
    await sleep(40);
  }
  return null;
}
async function timed(fn) {
  const started = performance.now();
  try {
    const value = await fn();
    return {value, ms: Math.round(performance.now() - started)};
  } catch (error) {
    return {error, ms: Math.round(performance.now() - started)};
  }
}
const step = (id, state, ms = 0, count = 0) => ({id, state, ms: Math.min(ms, 3600000), count: Math.min(count, 10000000)});
const settled = (id, run, count) => run.error ? step(id, 'failed', run.ms)
  : step(id, 'ok', run.ms, count(run.value));
const biggest = (items, key) => items.reduce((best, item) => (!best || key(item) > key(best)) ? item : best, null);

/** Runs the fixed sequence. `go(page)` switches the visible page, `openMapping(m)` opens a mapping in Mapping. */
export async function runGuidedCheck({snapshot, go, openMapping, onStep, shouldStop}) {
  const started = performance.now(), results = [], ctx = {root: [], mapping: null};
  const push = result => {results.push(result); onStep(result, results.length);};
  const stopped = () => shouldStop();
  const lensButton = name => [...document.querySelectorAll('main .atlas-lens button')].find(b => b.textContent.trim() === name);

  let r = await timed(() => api.overview(snapshot)); if (stopped()) return finish();
  push(settled('api_overview', r, () => 0));
  r = await timed(() => api.atlas(snapshot, '', '', undefined, 'structure')); if (stopped()) return finish();
  ctx.root = r.value ? r.value.items : [];
  push(r.error ? step('api_atlas_structure', 'failed', r.ms) : step('api_atlas_structure', ctx.root.length ? 'ok' : 'absent', r.ms, ctx.root.length));
  r = await timed(() => api.atlas(snapshot, '', '', undefined, 'workflow')); if (stopped()) return finish();
  push(r.error ? step('api_atlas_workflow', 'failed', r.ms) : step('api_atlas_workflow', r.value.items.length ? 'ok' : 'absent', r.ms, r.value.items.length));

  // Walk down the branch with most mappings, timing every level; remember the mapping with most operations.
  let level = ctx.root, slowest = 0, largest = 0, failed = false;
  for (let depth = 0; depth < 6 && !stopped(); depth += 1) {
    ctx.mapping = biggest([...(ctx.mapping ? [ctx.mapping] : []), ...level.filter(i => i.kind === 'mapping' && i.expandable)], i => i.counts?.operations || 0);
    const containers = level.filter(i => i.expandable && (i.kind === 'project' || i.kind === 'folder'));
    if (!containers.length) break;
    const pick = biggest(containers, i => i.counts?.mappings || 0);
    const opened = await timed(() => api.atlas(snapshot, pick.id, '', undefined, 'structure'));
    if (opened.error) {failed = true; break;}
    slowest = Math.max(slowest, opened.ms); level = opened.value.items; largest = Math.max(largest, level.length);
  }
  if (stopped()) return finish();
  push(failed ? step('api_atlas_largest_folder', 'failed', slowest)
    : step('api_atlas_largest_folder', ctx.root.length ? 'ok' : 'absent', slowest, largest));
  if (ctx.mapping) {
    r = await timed(() => api.atlas(snapshot, ctx.mapping.id, '', undefined, 'structure'));
    push(settled('api_atlas_largest_mapping', r, v => v.items.length));
    r = await timed(() => api.graph(snapshot, ctx.mapping.mapping_id));
    push(settled('api_mapping_graph', r, v => v.nodes.length));
  } else {
    push(step('api_atlas_largest_mapping', 'absent')); push(step('api_mapping_graph', 'absent'));
  }
  if (stopped()) return finish();
  r = await timed(() => api.atlasFlows(snapshot, ctx.root.map(i => i.id)));
  push(r.error ? step('api_atlas_flows', 'failed', r.ms)
    : step('api_atlas_flows', r.value.stats.linked_mapping_pairs ? 'ok' : 'absent', r.ms, r.value.edges.length));
  r = await timed(() => api.qualityMappings(snapshot, ''));
  push(r.error ? step('api_quality', 'failed', r.ms) : step('api_quality', r.value.items.length ? 'ok' : 'absent', r.ms, r.value.items.length));
  const named = ctx.root.find(i => (i.name || '').length >= 3);
  if (named) {
    r = await timed(() => api.atlasSearch(snapshot, named.name.slice(0, 3)));
    push(settled('api_search', r, v => v.items.length));
  } else push(step('api_search', 'absent'));
  if (stopped()) return finish();

  // What the screen did with the same data.
  if (!ctx.root.length) {
    ['ui_atlas_render', 'ui_atlas_expand', 'ui_atlas_workflow_render', 'ui_atlas_dataflow_render'].forEach(id => push(step(id, 'absent')));
  } else {
    const t1 = performance.now(); go('Atlas'); await sleep(60);
    let ms = await waitFor(() => nodes() >= 1);
    push(ms === null ? step('ui_atlas_render', 'timeout', TIMEOUT) : step('ui_atlas_render', 'ok', Math.round(performance.now() - t1), nodes()));
    const toggle = document.querySelector('main button.atlas-toggle[aria-expanded="false"]');
    if (ms !== null && toggle) {
      const before = nodes(); toggle.click();
      ms = await waitFor(() => nodes() > before);
      push(ms === null ? step('ui_atlas_expand', 'timeout', TIMEOUT) : step('ui_atlas_expand', 'ok', ms, nodes()));
    } else push(step('ui_atlas_expand', 'absent'));
    for (const [lens, id] of [['Workflow', 'ui_atlas_workflow_render'], ['Dataflow', 'ui_atlas_dataflow_render']]) {
      if (stopped()) return finish();
      const button = lensButton(lens);
      if (!button) {push(step(id, 'absent')); continue;}
      const t0 = performance.now(); button.click(); await sleep(80);
      ms = await waitFor(() => nodes() >= 1 && (lens !== 'Dataflow' || [...document.querySelectorAll('main p[role=status]')].some(p => /link|No pair/.test(p.textContent))));
      push(ms === null ? step(id, 'timeout', TIMEOUT) : step(id, 'ok', Math.round(performance.now() - t0), lens === 'Dataflow' ? document.querySelectorAll('main .react-flow__edge').length : nodes()));
    }
  }
  if (stopped()) return finish();
  const t2 = performance.now(); go('Quality'); await sleep(60);
  let ms = await waitFor(() => document.querySelectorAll('main table.live-matrix tbody tr').length >= 1);
  push(ms === null ? step('ui_quality_render', 'timeout', TIMEOUT) : step('ui_quality_render', 'ok', Math.round(performance.now() - t2), document.querySelectorAll('main table.live-matrix tbody tr').length));
  if (ctx.mapping) {
    const t3 = performance.now();
    openMapping({id: ctx.mapping.mapping_id, name: ctx.mapping.name, operations: ctx.mapping.counts?.operations}); await sleep(80);
    ms = await waitFor(() => nodes() >= 1);
    push(ms === null ? step('ui_mapping_render', 'timeout', TIMEOUT) : step('ui_mapping_render', 'ok', Math.round(performance.now() - t3), nodes()));
  } else push(step('ui_mapping_render', 'absent'));
  return finish();

  function finish() {
    return {steps: results, total_ms: Math.min(Math.round(performance.now() - started), 3600000), completed: results.length === 15};
  }
}

/** Sends the finished check: numbers and fixed words only. */
export async function reportCheck(outcome) {
  const delta = takeClientDelta();
  return api.uiReport({kind: 'selfcheck', browser: browserOf(), completed: outcome.completed, total_ms: outcome.total_ms,
    js_errors: delta.js_errors, failed_4xx: delta.failed_4xx, failed_5xx: delta.failed_5xx, failed_network: delta.failed_network,
    steps: outcome.steps});
}

const STATE_TEXT = {ok: 'Done', absent: 'Nothing to show here', failed: 'Failed', timeout: 'Did not finish in 30 s'};
export function CheckPage({state, onStart, onStop}) {
  const running = state.phase === 'running';
  return <section><h1>Guided check</h1>
    <p className="muted">Runs a fixed set of read-only steps on this repository: it opens the pages you use, measures how long
      each takes and how much was drawn, and notes errors. Nothing is changed. Names and texts are never recorded.</p>
    <div className="live-message"><p>What leaves this page: whole numbers (milliseconds and counts), fixed step words, your browser family
      and error counts, sent to this same server and added to the next return file. Nothing else.</p></div>
    <div className="button-row"><Button primary disabled={running} onClick={onStart}>Run the guided check</Button>
      {running && <Button onClick={onStop}>Stop</Button>}</div>
    {state.phase === 'running' && <p role="status">Running step {state.steps.length + 1} of 15. The page will change while it runs.</p>}
    {state.steps.length > 0 && <div className="live-table-wrap"><table className="live-table" aria-label="Guided check results">
      <thead><tr><th>Step</th><th>Result</th><th>Milliseconds</th><th>Items</th></tr></thead>
      <tbody>{state.steps.map(s => <tr key={s.id}><th scope="row">{STEP_LABELS[s.id] || s.id}</th>
        <td><span className={'chip chip-' + (s.state === 'ok' ? 'known' : s.state === 'absent' ? 'no_content' : 'unknown')}>{STATE_TEXT[s.state]}</span></td>
        <td>{s.ms}</td><td>{s.count}</td></tr>)}</tbody></table></div>}
    {state.phase === 'done' && <p role="status">{state.saved === true
      ? 'The result was saved on this host and will be in the next return file (run collect.sh).'
      : state.saved === false ? 'The result could not be saved. Copy the table by hand into the validation answers.' : ''}
      {state.completed ? '' : ' The check was stopped before the end; the steps shown were saved as they are.'}</p>}
  </section>;
}

export function ReportProblem({page, onClose}) {
  const vocabulary = useRead('ui-vocabulary', signal => api.uiVocabulary(signal));
  const [selectedPage, setSelectedPage] = useState(page), [category, setCategory] = useState('other'), [message, setMessage] = useState('');
  async function submit(event) {
    event.preventDefault();
    try {await api.uiReport({kind: 'problem', page: selectedPage, category}); setMessage('Recorded on this host. It will be in the next return file.');}
    catch { setMessage('It could not be recorded. Try again later.'); }
  }
  const v = vocabulary.data;
  return <aside className="live-guide" aria-label="Report a problem"><div className="section-header"><h2>Report a problem</h2>
    <Button onClick={onClose}>Close</Button></div>
    <p className="small muted">Pick the page and what kind of problem it is. No text is stored; describe details separately if needed.</p>
    {v && <form onSubmit={submit}><label>Page<select value={selectedPage} onChange={e => setSelectedPage(e.target.value)}>
      {v.pages.map(p => <option key={p}>{p}</option>)}</select></label>
      <label>What kind of problem<select value={category} onChange={e => setCategory(e.target.value)}>
        {v.categories.map(c => <option key={c} value={c}>{CATEGORY_LABELS[c] || c}</option>)}</select></label>
      <Button primary type="submit">Record</Button></form>}
    {message && <p role="status">{message}</p>}</aside>;
}

/** Counts browser errors and flushes them as numbers when the tab is hidden or every five minutes. */
export function installClientErrorCapture(stats) {
  window.addEventListener('error', () => {stats.js_errors += 1;});
  window.addEventListener('unhandledrejection', () => {stats.js_errors += 1;});
  const flush = () => {
    const delta = takeClientDelta();
    if (Object.values(delta).some(n => n > 0)) api.uiReport({kind: 'client_errors', ...delta}).catch(() => {});
  };
  document.addEventListener('visibilitychange', () => {if (document.visibilityState === 'hidden') flush();});
  setInterval(flush, 300000);
}
