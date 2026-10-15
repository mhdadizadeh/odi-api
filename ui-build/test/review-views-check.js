// G-02 per-mapping quality, G-03 review item detail, G-04 resizable inspector, G-06 live-page guides
// (docs/evaluation-2026-10-16.md). Synthetic data (serve_synthetic.py --dense: it has review items); run with
// run-check.mjs --sign-in.
async (page) => {
  const checks = [], errors = [];
  const ok = (v, t) => { if (!v) throw Error(t); checks.push(t); };
  page.on('pageerror', e => errors.push(e.message));
  const nav = name => page.getByRole('navigation').getByRole('button', {name, exact: true}).click();

  // G-02: matrix per mapping, detail with meanings, open the mapping
  await nav('Quality');
  const matrix = page.getByRole('table', {name: 'Quality by mapping'});
  await matrix.waitFor();
  ok(await matrix.locator('tbody tr').count() === 4, 'one matrix row per mapping');
  ok(!/score/i.test(await matrix.innerText()), 'matrix makes no score claim');
  await matrix.getByRole('button', {name: 'LOAD_FACT', exact: true}).click();
  const detail = page.getByRole('region', {name: 'Mapping quality detail'});
  await detail.waitFor();
  ok((await detail.innerText()).includes('What this means'), 'each dimension is explained');
  ok(await detail.getByRole('table').locator('tbody tr').count() === 6, 'six dimensions listed separately');
  await detail.getByRole('button', {name: 'Open mapping', exact: true}).click();
  await page.getByRole('heading', {name: 'LOAD_FACT', exact: true}).waitFor();
  ok(true, 'quality detail opens the mapping');

  // G-04: the inspector can be resized with the keyboard (and by dragging the same separator)
  const separator = page.getByRole('separator', {name: 'Resize inspector'});
  await separator.waitFor();
  const before = await page.locator('.live-shell .inspector').evaluate(e => e.getBoundingClientRect().width);
  await separator.press('ArrowLeft'); await separator.press('ArrowLeft');
  const after = await page.locator('.live-shell .inspector').evaluate(e => e.getBoundingClientRect().width);
  ok(after > before + 30, 'ArrowLeft widens the inspector (' + Math.round(before) + ' -> ' + Math.round(after) + ')');
  ok(Math.abs(Number(await separator.getAttribute('aria-valuenow')) - after) <= 2, 'separator reports the inspector width');

  // G-03: review item detail before navigation
  await nav('Overview');
  await page.getByRole('heading', {name: 'Where to look closer', exact: true}).waitFor();
  await page.locator('main .live-list').nth(1).locator('button').first().click();
  const review = page.getByRole('region', {name: 'Review item detail'});
  await review.waitFor();
  const reviewText = await review.innerText();
  ok(reviewText.includes('Reason code') && reviewText.includes('Occurrences'), 'review detail shows code and count');
  ok(reviewText.includes('does not mean') , 'review detail states what the reason does not claim');

  // G-06: page guide with the matching tour steps
  await nav('Lineage');
  await page.getByRole('button', {name: 'Page guide', exact: true}).click();
  const guide = page.getByRole('complementary', {name: 'Page guide'});
  await guide.waitFor();
  ok((await guide.innerText()).includes('not execution history'), 'lineage guide states the limit');
  const href = await guide.getByRole('link').first().getAttribute('href');
  ok(/\/workspace\/tour\/\?tour=product&step=T09/.test(href), 'guide links to the matching tour step');
  await page.getByRole('button', {name: 'Close guide', exact: true}).click();
  ok(await page.getByRole('complementary', {name: 'Page guide'}).count() === 0, 'guide closes');
  ok(errors.length === 0, 'no page errors');
  return {passed: checks.length, checks, errors};
}
