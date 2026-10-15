// G-05 (docs/evaluation-2026-10-16.md): layout and render cost on invented dense, multi-target and cyclic data.
// Server: serve_synthetic.py --dense; run with run-check.mjs --sign-in. Returns timings in milliseconds.
async (page) => {
  const checks = [], errors = [], timings = {};
  const ok = (v, t) => { if (!v) throw Error(t); checks.push(t); };
  page.on('pageerror', e => errors.push(e.message));
  const overlaps = () => page.evaluate(() => {
    const r = [...document.querySelectorAll('.react-flow__node')].map(n => n.getBoundingClientRect());
    let n = 0;
    for (let i = 0; i < r.length; i++) for (let j = i + 1; j < r.length; j++)
      if (r[i].left < r[j].right - 1 && r[j].left < r[i].right - 1 && r[i].top < r[j].bottom - 1 && r[j].top < r[i].bottom - 1) n++;
    return n;
  });
  const settled = async (nodes, edges) => {
    const t = Date.now();
    await page.waitForFunction(([n, e]) => document.querySelectorAll('.react-flow__node').length === n &&
      document.querySelectorAll('.react-flow__edge').length === e, [nodes, edges], {timeout: 30000}).catch(async () => {
      const seen = await page.evaluate(() => [document.querySelectorAll('.react-flow__node').length, document.querySelectorAll('.react-flow__edge').length]);
      throw Error('expected ' + nodes + '/' + edges + ' nodes/edges, saw ' + seen.join('/')); });
    return Date.now() - t;
  };
  let t = Date.now();
  await page.getByRole('combobox', {name: 'Mapping', exact: true}).selectOption('3');
  await settled(45, 59); timings.denseNative = Date.now() - t;
  ok(await overlaps() === 0, 'dense native layout has no overlapping nodes');
  t = Date.now(); await page.getByRole('button', {name: 'Show fields', exact: true}).click();
  await page.waitForFunction(() => document.querySelectorAll('.node-field').length === 12); await settled(45, 59);
  timings.denseFields = Date.now() - t;
  ok(await overlaps() === 0, 'expanded fields do not overlap neighbours');
  t = Date.now(); await page.getByRole('button', {name: 'Compare', exact: true}).click();
  await settled(90, 117); timings.denseCompare = Date.now() - t;
  t = Date.now(); await page.getByRole('button', {name: 'Standard model', exact: true}).click();
  await settled(45, 58); timings.denseStandard = Date.now() - t;
  ok(await overlaps() === 0, 'dense standard layout has no overlapping nodes');
  await page.getByRole('button', {name: 'ODI native', exact: true}).click();
  await page.getByRole('combobox', {name: 'Mapping', exact: true}).selectOption('4');
  await settled(3, 2);
  ok(true, 'mapping that closes a dataset cycle renders');
  await page.getByRole('navigation').getByRole('button', {name: 'Lineage', exact: true}).click();
  t = Date.now();
  await page.getByRole('combobox', {name: 'Dataset', exact: true}).selectOption('ODS.SRC');
  await page.locator('.react-flow__edge').first().waitFor(); timings.cyclicLineage = Date.now() - t;
  const lineage = await page.evaluate(() => ({nodes: document.querySelectorAll('.react-flow__node').length,
    edges: document.querySelectorAll('.react-flow__edge').length}));
  ok(lineage.nodes === 5 && lineage.edges >= 5, 'cyclic multi-target lineage keeps every dataset once (' + JSON.stringify(lineage) + ')');
  ok(await overlaps() === 0, 'cyclic lineage layout has no overlapping nodes');
  await page.evaluate(() => scrollTo(0, 0));
  await page.screenshot({path: 'output/playwright/workspace-dense-lineage.png', fullPage: true});
  ok(errors.length === 0, 'no page errors');
  return {passed: checks.length, checks, errors, counts: {timings, lineage}};
}
