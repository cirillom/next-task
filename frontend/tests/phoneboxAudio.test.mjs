import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

const source = await readFile(new URL('../public/phonebox.js', import.meta.url), 'utf8');
const flush = async () => { for (let i=0;i<12;i++) await Promise.resolve(); };

async function widget({saved=false, blocked=false, dismissWait=Promise.resolve()} = {}) {
  let now=Date.parse('2026-12-07T15:00:00Z');
  let current={state:'running',phase:'focus',task_id:null,ends_at:new Date(now+1000).toISOString(),scope:{include_tag_ids:[],exclude_tag_ids:[],tag_match:'all'}};
  const elements=new Map(), intervals=new Map(), contexts=[], tones=[];
  function element(id) {
    if (!elements.has(id)) elements.set(id,{
      hidden:false,disabled:false,textContent:'',value:'test-token',
      classList:{toggle(){}},setAttribute(){},replaceChildren(){},append(){},reportValidity:()=>true,
      querySelector:()=>element(id+' button')
    });
    return elements.get(id);
  }
  class AudioContext {
    constructor() { this.state='suspended'; this.currentTime=0; this.destination={}; contexts.push(this); }
    async resume() { if (!blocked) this.state='running'; this.onstatechange?.(); }
    async close() { this.state='closed'; this.onstatechange?.(); }
    createOscillator() {
      const tone={frequency:{setValueAtTime(value){tone.hz=value;}},connect(){},disconnect(){},start(){tones.push(tone);},stop(){tone.stops=(tone.stops||0)+1;}};
      return tone;
    }
    createGain() { return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}}; }
  }
  const copy={enableSound:'Enable sound',soundUnavailable:'Sound unavailable',alarm:'Alarm',dismiss:'Dismiss',start:'Start'};
  const fetch=async (url,options={}) => {
    const path=new URL(url).pathname;
    let data;
    if(path.includes('/copy/')) data=copy;
    else if(path.endsWith('/me')) data={id:1,language:'en'};
    else if(path.endsWith('/settings')) data={focus_minutes:25,short_break_minutes:5,long_break_minutes:15,alert_mode:'alarm'};
    else if(path.endsWith('/tags') || path.endsWith('/tasks')) data=[];
    else if(path.endsWith('/session/dismiss') || path.endsWith('/session/skip')) {if(path.endsWith('/dismiss')) await dismissWait; current={...current,state:'ready',phase:'short-break',ends_at:null}; data=current;}
    else if(path.endsWith('/session') && options.method==='DELETE') {current=null;}
    else if(path.endsWith('/session')) data=current && {...current,server_now:new Date(now).toISOString()};
    else throw new Error('Unexpected request: '+path);
    return {ok:true,status:options.method==='DELETE'?204:200,json:async()=>data};
  };
  vm.runInNewContext(source,{
    document:{documentElement:{},currentScript:{src:'https://tasks.example/phonebox.js'},getElementById:element,querySelector:element,querySelectorAll:()=>[],createElement:()=>element(Symbol()),addEventListener(){}},
    window:{addEventListener(){}},navigator:{language:'en'},
    localStorage:{getItem:key=>saved && key==='next-task-widget-token'?'saved-token':null,setItem(){},removeItem(){}},
    Date:class extends Date {static now(){return now;}},AudioContext,URL,URLSearchParams,Intl,fetch,
    setInterval:(callback,delay)=>intervals.set(delay,callback)
  });
  await flush();
  if(!saved) {element('connect button').onclick(); await flush();}
  return {element,contexts,tones,
    async tick(ms=0) {now+=ms; intervals.get(250)(); await flush();},
    async poll(next) {current=next; intervals.get(1500)(); await flush();},
    session:()=>current
  };
}

test('widget repeats the alarm and stops after another device dismisses it', async () => {
  const app=await widget();
  assert.equal(app.contexts[0].state,'running');
  assert.equal(app.element('enable-sound').hidden,true);
  assert.equal(app.tones.length,0);
  await app.poll({...app.session(),state:'ringing'});
  await app.tick();
  assert.equal(app.element('phase').textContent,'Alarm');
  assert.deepEqual(app.tones.map(t=>t.hz),[740,920,740]);
  await app.tick(1200);
  assert.equal(app.tones.length,6);
  await app.poll({...app.session(),state:'ready',phase:'short-break',ends_at:null});
  assert.ok(app.tones.every(t=>t.stops>=2),'Dismissal must cancel scheduled audio');
  await app.tick(3000);
  assert.equal(app.tones.length,6);
});

test('widget chimes once on natural expiry but stays silent on a manual skip', async () => {
  const app=await widget();
  await app.tick(1100);
  await app.poll({...app.session(),state:'ready',phase:'short-break',ends_at:null});
  assert.deepEqual(app.tones.map(t=>t.hz),[660,880]);
  await app.tick(3000);
  assert.equal(app.tones.length,2);
  const skipped=await widget();
  await skipped.element('period').onclick();
  assert.equal(skipped.tones.length,0);
});

test('widget exposes audio activation after reload and keeps a prompt when playback is blocked', async () => {
  const app=await widget({saved:true});
  assert.equal(app.contexts.length,0);
  assert.equal(app.element('enable-sound').hidden,false);
  app.element('enable-sound').onclick();
  await flush();
  assert.equal(app.element('enable-sound').hidden,true);
  const blocked=await widget({blocked:true});
  assert.equal(blocked.element('enable-sound').hidden,false);
  await blocked.poll({...blocked.session(),state:'ringing'});
  await blocked.tick();
  assert.equal(blocked.tones.length,0,'Blocked contexts must never accumulate scheduled alarms');
});

test('ending the session or signing out silences the widget alarm', async () => {
  for(const action of ['end-session','sign-out']) {
    const app=await widget();
    await app.poll({...app.session(),state:'ringing',phase:'short-break'});
    await app.tick();
    assert.deepEqual(app.tones.map(t=>t.hz),[620,800,620]);
    await app.element(action).onclick();
    await app.tick(2000);
    assert.equal(app.tones.length,3);
    assert.ok(app.tones.every(t=>t.stops>=2));
    if(action==='sign-out') assert.equal(app.contexts[0].state,'closed');
  }
});

test('local dismissal stays silent while the server confirms it', async () => {
  let confirm;
  const app=await widget({dismissWait:new Promise(resolve=>{confirm=resolve;})});
  await app.poll({...app.session(),state:'ringing'});
  await app.tick();
  const dismissed=app.element('period').onclick();
  await app.tick(2000);
  assert.equal(app.tones.length,3);
  confirm(); await dismissed;
  await app.tick(2000);
  assert.equal(app.tones.length,3);
});
