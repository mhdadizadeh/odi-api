// Count-only walk of every workspace page, the previous interface and the tour on a repository-backed service.
// Run with run-check.mjs (--sign-in with a temporary account). It returns numbers and booleans only: no labels,
// names, expressions or screenshots, so its output may be recorded from the development sample.
async (page) => {
  const n = {pageErrors: 0, consoleErrors: 0, external: 0, http4xx5xx: {}, alerts: {}, timings: {}};
  const origin = new URL(page.url()).origin;
  page.on('pageerror', () => n.pageErrors++);
  page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) n.consoleErrors++; });
  page.on('request', r => { const u = r.url(); if (!u.startsWith(origin) && !u.startsWith('data:') && !u.startsWith('blob:')) n.external++; });
  page.raw.on('response', r => { if (r.status() >= 400) { const k = r.status() + ' ' + new URL(r.url()).pathname; n.http4xx5xx[k] = (n.http4xx5xx[k] || 0) + 1; } });
  const nav = name => page.getByRole('navigation').getByRole('button', {name, exact: true}).click();
  const settle = async (ms = 30000) => {
    const t = Date.now();
    await page.waitForFunction(() => !document.querySelector('main [role=status].empty, main p[role=status]') ||
      ![...document.querySelectorAll('main [role=status]')].some(e => /Loading|Arranging/.test(e.textContent)), undefined, {timeout: ms}).catch(() => {});
    return Date.now() - t;
  };
  const alerts = async where => { const c = await page.locator('main [role=alert]').count(); if (c) n.alerts[where] = (n.alerts[where] || 0) + c; };
  const time = (k, v) => { (n.timings[k] ||= []).push(v); };
  const options = sel => page.evaluate(s => [...(document.querySelector(s)?.options || [])].map(o => o.value).filter(Boolean), sel);
  const choose = (sel, value) => page.evaluate(([s, v]) => { const e = document.querySelector(s);
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(e, v); e.dispatchEvent(new Event('change', {bubbles: true})); }, [sel, value]);

  // Overview
  await nav('Overview'); time('overview', await settle()); await alerts('overview');
  n.overview = await page.evaluate(() => ({start: document.querySelectorAll('main .live-list')[0]?.children.length ?? 0,
    review: document.querySelectorAll('main .live-list')[1]?.children.length ?? 0}));

  // Mapping: every mapping on the first page, its graph, compare view and each inspector tab of one operation
  await nav('Mapping'); await settle();
  const mappings = await options('main select[aria-label=Mapping]');
  n.mapping = {listed: mappings.length, graphs: 0, emptyGraphs: 0, nodes: 0, partial: 0, tabsVisited: 0, maxNodes: 0};
  for (const [i, id] of mappings.entries()) {
    const t = Date.now();
    await choose('main select[aria-label=Mapping]', id);
    await page.waitForFunction(() => document.querySelector('main .react-flow__node') || document.querySelector('main [role=alert]') ||
      /No operations returned/.test(document.querySelector('main')?.innerText || ''), undefined, {timeout: 30000}).catch(() => {});
    time('mappingGraph', Date.now() - t); await alerts('mapping');
    const c = await page.locator('main .react-flow__node').count();
    if (c) { n.mapping.graphs++; n.mapping.nodes += c; n.mapping.maxNodes = Math.max(n.mapping.maxNodes, c); } else n.mapping.emptyGraphs++;
    if (await page.getByText('Partial graph:', {exact: false}).count()) n.mapping.partial++;
    if (i < 10) {
      await page.getByRole('button', {name: 'Compare', exact: true}).click(); await settle();
      await page.getByRole('button', {name: 'ODI native', exact: true}).click();
      const first = page.locator('main .live-operation-list').first().locator('button.button');
      if (await first.count()) {
        await first.first().click(); await settle();
        for (const tab of ['Fields', 'Expression', 'Evidence', 'Quality', 'Physical']) {
          await page.getByRole('tab', {name: tab, exact: true}).click(); time('inspectorTab', await settle()); await alerts('inspector'); n.mapping.tabsVisited++;
        }
      }
    }
  }

  // Explorer and artifacts: hierarchy root and every object kind
  for (const pageName of ['Explorer', 'Artifacts']) {
    await nav(pageName); await settle(); await alerts(pageName);
    const kinds = await options('main .live-toolbar select');
    n[pageName] = {kinds: kinds.length, objects: 0, unavailable: 0, selected: 0};
    for (const k of kinds) {
      const t = Date.now(); await choose('main .live-toolbar select', k); time('objects', Date.now() - t + await settle()); await alerts(pageName);
      const text = await page.locator('main').innerText();
      const m = /(\d+) matching objects/.exec(text); n[pageName].objects += m ? Number(m[1]) : 0;
      if (/dataset unavailable/.test(text)) n[pageName].unavailable++;
      const objects = page.locator('main .live-object-layout .live-operation-list').first().locator('button.button');
      if (await objects.count()) { await objects.first().click(); await settle(); n[pageName].selected++; await alerts(pageName); }
    }
  }

  // Lineage: first ten datasets, dataset graph and first column graph
  await nav('Lineage'); await settle();
  const datasets = await options('main .live-results select');
  n.lineage = {datasets: datasets.length, graphs: 0, columnGraphs: 0, nodes: 0};
  for (const d of datasets.slice(0, 10)) {
    const t = Date.now(); await choose('main .live-results select', d);
    await page.waitForFunction(() => document.querySelector('main .react-flow__node') || document.querySelector('main [role=alert]'), undefined, {timeout: 30000}).catch(() => {});
    time('lineageGraph', Date.now() - t); await alerts('lineage'); await settle();
    const c = await page.locator('main .react-flow__node').count(); if (c) { n.lineage.graphs++; n.lineage.nodes += c; }
    const cols = page.locator('main section.live-operation-list').last().locator('button.button');
    if (await cols.count()) { await cols.first().click(); await settle(); await alerts('lineage-column');
      if (await page.locator('main .react-flow__node').count()) n.lineage.columnGraphs++; }
  }

  // Workflows: first ten packages
  await nav('Workflows'); await settle(); await alerts('workflows');
  const packages = await options('main .live-results select');
  n.workflows = {packages: packages.length, graphs: 0};
  for (const p of packages.slice(0, 10)) {
    await choose('main .live-results select', p); time('workflowGraph', await settle()); await alerts('workflows');
    if (await page.locator('main .react-flow__node').count()) n.workflows.graphs++;
  }

  // Quality
  await nav('Quality'); time('quality', await settle()); await alerts('quality');
  n.quality = {rows: await page.locator('main .live-table tbody tr').count()};

  // Previous interface: search, first table graph, model tab, first mapping, first operation
  await page.goto(origin + '/'); await page.waitForFunction(() => !document.getElementById('app-view')?.hidden, undefined, {timeout: 20000}).catch(() => {});
  n.legacy = {signedIn: await page.evaluate(() => !document.getElementById('app-view').hidden)};
  if (n.legacy.signedIn) {
    await page.evaluate(() => document.querySelector('#search-form, form#search')?.requestSubmit?.());
    await page.waitForFunction(() => document.querySelectorAll('#results button').length > 0, undefined, {timeout: 20000}).catch(() => {});
    n.legacy.tables = await page.locator('#results button').count();
    if (n.legacy.tables) { await page.locator('#results li:first-child button').click();
      await page.waitForFunction(() => document.querySelectorAll('.react-flow__node').length > 0, undefined, {timeout: 20000}).catch(() => {});
      n.legacy.tableGraphNodes = await page.locator('#graph .react-flow__node, .react-flow__node').count(); }
    await page.locator('#tab-model').click();
    await page.waitForFunction(() => document.querySelectorAll('#mappings button').length > 0, undefined, {timeout: 20000}).catch(() => {});
    n.legacy.mappings = await page.locator('#mappings button').count();
    if (n.legacy.mappings) { await page.locator('#mappings li:first-child button').click();
      await page.waitForFunction(() => document.querySelectorAll('#model-graph .react-flow__node').length > 0, undefined, {timeout: 20000}).catch(() => {});
      n.legacy.operationNodes = await page.locator('#model-graph .react-flow__node').count(); }
    await page.locator('#tab-workflow').click(); await page.waitForTimeout(1500);
    n.legacy.inventoryRows = await page.locator('#inventory tbody tr').count();
  }

  // Tour: synthetic only; must not read repository APIs
  const tourApi = [];
  page.on('request', r => { const p = new URL(r.url()).pathname; if (p.startsWith('/api/') && p !== '/api/preferences/tour' && p !== '/api/session') tourApi.push(1); });
  await page.goto(origin + '/workspace/tour/?tour=product&step=T01');
  await page.waitForFunction(() => document.body.innerText.length > 200, undefined, {timeout: 20000}).catch(() => {});
  await page.waitForTimeout(1500);
  n.tour = {loaded: await page.evaluate(() => document.body.innerText.length > 200), repositoryApiCalls: tourApi.length};
  for (const k of Object.keys(n.timings)) { const v = n.timings[k].sort((a, b) => a - b);
    n.timings[k] = {count: v.length, p50: v[Math.floor(v.length / 2)], p95: v[Math.min(v.length - 1, Math.floor(v.length * 0.95))], max: v.at(-1)}; }
  return {passed: 1, counts: n};
}
