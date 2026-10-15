// Evaluation finding E-08 (docs/evaluation-2026-10-16.md): user-facing panels show readable fields; raw JSON is only
// available inside a closed "Technical detail" disclosure. Synthetic data; run with run-check.mjs --sign-in.
async (page) => {
  const checks = [], errors = [];
  const ok = (v, t) => { if (!v) throw Error(t); checks.push(t); };
  page.on('pageerror', e => errors.push(e.message));
  const nav = name => page.getByRole('navigation').getByRole('button', {name, exact: true}).click();
  const rawVisible = () => page.evaluate(() => [...document.querySelectorAll('main pre')].filter(p =>
    p.offsetParent !== null && !p.closest('details:not([open])') && !p.closest('.live-profile') &&
    p.getAttribute('aria-label') !== 'Original expression' && !p.closest('.live-tree')).length);
  const noRaw = async where => ok(await rawVisible() === 0, where + ': no raw JSON outside technical detail');

  await page.getByRole('combobox', {name: 'Mapping', exact: true}).selectOption('1');
  await page.getByRole('button', {name: 'FACT · DATASTORE', exact: true}).click();
  await page.getByRole('heading', {name: 'FACT', exact: true}).waitFor();
  await noRaw('inspector fields');
  ok(await page.locator('.inspector-content').getByText('Technical detail', {exact: true}).count() >= 1, 'operation keeps a technical disclosure');
  await page.getByRole('tab', {name: 'Physical', exact: true}).click();
  await page.getByText('Context: PRD · source: repository_default').waitFor();
  ok((await page.locator('.inspector-content').innerText()).includes('Schema'), 'physical binding shows named fields');
  await noRaw('physical binding');

  await nav('Lineage');
  await page.getByRole('combobox', {name: 'Dataset', exact: true}).selectOption('DW.FACT');
  await page.getByText('Flows · rules and interpretation').waitFor();
  await noRaw('lineage selection and flows');

  await nav('Workflows');
  await page.getByRole('combobox', {name: 'Package', exact: true}).selectOption({index: 1}).catch(async () => {
    const v = await page.evaluate(() => document.querySelector('main select').options[1].value);
    await page.getByRole('combobox', {name: 'Package', exact: true}).selectOption(v); });
  await page.getByText('Package steps · control flow, not data lineage').waitFor();
  await page.locator('main .live-operation-list button.button').first().click();
  await page.getByText('Step, retry settings and provenance').waitFor();
  await noRaw('package step');

  await nav('Explorer');
  await page.locator('.live-hierarchy button.button').first().click();
  await noRaw('hierarchy selection');
  await page.getByRole('combobox', {name: 'Object kind', exact: true}).selectOption('load_plan');
  await page.getByRole('button', {name: 'Synthetic load plan', exact: true}).click();
  await page.getByText('Load plan containment · not execution order').waitFor();
  await noRaw('object metadata and load plan');

  await nav('Quality');
  await page.locator('main .live-operation-list button.button').first().click();
  await noRaw('quality row detail');
  ok(errors.length === 0, 'no page errors');
  return {passed: checks.length, checks, errors};
}
