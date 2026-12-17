import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

test('the Shredbound header offers links to the public dashboard roots only', () => {
  const page = readFileSync(new URL('../dist/pages/index.html', import.meta.url), 'utf8');
  const header = page.match(/<header class="site-header">([\s\S]+?)<\/header>/)[1];
  assert.match(header, /aria-controls="dashboards"/);
  assert.match(header, /Switch dashboard/);
  const dialog = page.match(/<dialog id="dashboards"[^>]*>([\s\S]+?)<\/dialog>/)[1];
  const destinations = [...dialog.matchAll(/<a href="([^"]+)"/g)].map(match => match[1]);
  assert.deepEqual(destinations, [
    'https://xoxy123.github.io/dialdesk/',
    'https://xoxy123.github.io/studywarts-dashboard/'
  ]);
  assert.match(dialog, /aria-current="page">Shredbound/);
});
