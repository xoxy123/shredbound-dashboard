import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {accounts, postText, stageLabel, validPlan} from '../src/posts.js';
import worker from '../dist/server/index.js';

test('Posts serves the same module on Pages and Worker without shipping local drafts', async () => {
  const page = readFileSync('dist/pages/posts.js','utf8');
  const response = await worker.fetch(new Request('https://example.org/posts.js'), {});
  assert.equal(response.status,200);
  assert.equal(await response.text(),page);
  assert.match(readFileSync('dist/pages/client.js','utf8'), /import '\.\/posts\.js'/);
  assert.doesNotMatch(page,/\/api\/records|\/api\/media|adminSecret|supabase|localStorage\.clear/);
});

test('only project accounts are valid, and Shorts separates title and description', () => {
  assert.deepEqual(Object.keys(accounts).sort(),[
    'instagram:shredbound.game','tiktok:shredbound.clips','tiktok:shredbound.official','youtube:shredbound'
  ]);
  const draft={id:'a',title:'Test',target:'youtube:shredbound',caption:'Test',beats:[]};
  assert.ok(validPlan(draft));
  assert.equal(validPlan({...draft, target:'instagram:example'}), false);
  assert.equal(validPlan({...draft, id:'__proto__'}),false);
  assert.equal(validPlan({...draft, beats:[['0–3','no shot']]}),false);
  assert.throws(()=>postText('youtube:example','Title','Text'));
  assert.throws(()=>postText(draft.target,'','short'));
  assert.throws(()=>postText(draft.target,'x'.repeat(101),'short'));
  assert.equal(postText(draft.target,'Title','Text'),'Title\nText');
  assert.equal(postText('tiktok:shredbound.official','Title','Text'),'Text');
});

test('preparing, review and explicit publication have distinct states', () => {
  const d={checks:[]};
  assert.equal(stageLabel(d),'Att spela in');
  d.filename='clip.mp4';
  assert.equal(stageLabel(d),'Video klar');
  d.job='pending';
  assert.equal(stageLabel(d),'I Chrome');
  d.prepared=true;
  assert.equal(stageLabel(d),'Förberedd');
  delete d.job;
  assert.equal(stageLabel(d),'Förberedd');
  d.live=true;
  assert.equal(stageLabel(d),'Publicerad');
});
