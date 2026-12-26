import {test} from 'node:test';
import assert from 'node:assert/strict';
import {validPlan} from '../src/posts.js';

const line='Där satt den!';
const entry={title:'Trick',caption:'#skidor',hook:'Kan jag landa?',voice:[line],subs:[line],
  srt:'1\r\n00:00:00,000 --> 00:00:03,000\r\n'+line+'\r\n'};
const plan={id:'rail',title:'Rail',target:'youtube:shredbound',caption:'Try it.',
  beats:[['0–3','Landed!','Räcke']],locales:{en:entry,sv:entry}};

test('Each imported voice and subtitle matches one beat, with a usable title and SRT',()=>{
  assert.ok(validPlan(plan));
  for(const partial of [{voice:[]},{voice:['bad','extra']},{subs:['']},{subs:null},{srt:'nothing'},
    {caption:5},{title:'a'.repeat(101)},{title:'<a>'},{hook:''}]){
    assert.equal(validPlan({...plan,locales:{...plan.locales,sv:{...entry,...partial}}}),false);
  }
  assert.equal(validPlan({...plan,locales:{sv:entry}}),false);
  assert.equal(validPlan({...plan,locales:{en:entry,other:entry}}),false);
});

test('Local exports must match their plan ID and a supported voice/text pair exactly',()=>{
  const path='/edits/rail/en-sv.mp4';
  assert.ok(validPlan({...plan,exports:{'en-sv':path}}));
  for(const bad of ['https://other.invalid'+path,'//other.invalid'+path,path+'?x',path+'#x',
    '/edits/rail/sv-en.mp4','/edits/rail/../rail/en-sv.mp4','/edits/other/en-sv.mp4',null]){
    assert.equal(validPlan({...plan,exports:{'en-sv':bad}}),false);
  }
  assert.equal(validPlan({...plan,exports:{'de-sv':'/edits/rail/de-sv.mp4'}}),false);
});
