// G-01 (docs/evaluation-2026-10-16.md): native nodes list their stored fields; collapse and a table view.
// Synthetic data (serve_synthetic.py); run with run-check.mjs --sign-in.
async (page) => {
  const checks = [], errors = [];
  const ok = (v, t) => { if (!v) throw Error(t); checks.push(t); };
  page.on('pageerror', e => errors.push(e.message));
  await page.getByRole('combobox', {name: 'Mapping', exact: true}).selectOption('1');
  await page.locator('.react-flow__node').first().waitFor();
  const srcNode = () => page.locator('.react-flow__node').filter({hasText: 'SRC'}).first();
  ok((await srcNode().innerText()).includes('2 fields · collapsed'), 'collapsed node states its field count');
  await page.getByRole('button', {name: 'Show fields', exact: true}).click();
  await page.waitForFunction(() => document.querySelectorAll('.node-field').length === 4);
  await page.locator('.react-flow__edge').first().waitFor();
  ok(await page.locator('.react-flow__edge').count() === 2, 'expanded nodes keep their connections (layout settles)');
  const text = await srcNode().innerText();
  ok(text.indexOf('ID') >= 0 && text.indexOf('LABEL') > text.indexOf('ID'), 'fields listed in stored order');
  ok(text.includes('NUMBER'), 'stored data-server type shown');
  await page.getByRole('button', {name: 'Hide fields', exact: true}).click();
  await page.waitForFunction(() => document.querySelectorAll('.node-field').length === 0);
  ok(true, 'fields collapse again');
  await page.getByRole('button', {name: 'Table view', exact: true}).click();
  const table = page.getByRole('table', {name: 'Native components and stored fields'});
  await table.waitFor();
  const rows = await table.locator('tbody tr').count();
  ok(rows === 5, 'table lists every stored field plus components without fields (' + rows + ')');
  ok((await table.innerText()).includes('No stored fields'), 'component without rows is not given invented fields');
  await page.getByRole('button', {name: 'Graph view', exact: true}).click();
  await page.locator('.react-flow__node').first().waitFor();
  ok(errors.length === 0, 'no page errors');
  return {passed: checks.length, checks, errors};
}
