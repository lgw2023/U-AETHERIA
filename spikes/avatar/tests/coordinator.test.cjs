const test = require('node:test');
const assert = require('node:assert/strict');
const {Coordinator} = require('../web/coordinator.js');

test('only the latest visible first frame can replace a binding', async () => {
  const pending = new Map(), disposed = [], visible = [];
  const adapter = {
    prepare: id => new Promise((ok, fail) => pending.set(id, {ok, fail})),
    show: model => visible.push(model), dispose: model => disposed.push(model), stop() {}
  };
  const c = new Coordinator(adapter);
  const bind = outfit => c.bind('same-character', outfit);
  const original = bind('origin');
  pending.get('origin').ok('origin');
  assert.equal((await original).status, 'completed');
  const slow = bind('slow'), last = bind('last');
  pending.get('last').fail(Error());
  assert.equal((await last).status, 'failed');
  pending.get('slow').ok('slow');
  assert.equal((await slow).status, 'stale_generation');
  assert.deepEqual(visible, ['origin']);
  assert.deepEqual(disposed, ['slow']);
  assert.equal(c.binding.outfit_id, 'origin');
});

const states = ['idle','attentive','listening','thinking','speaking','reacting','resting','unavailable'];
function fixture() {
  const receipts = [], stopped = [], controls = [];
  const adapter = {
    async prepare(outfit){return {outfit}}, show(){}, dispose(){}, preferences(){},
    capabilities(){return ['portrait','gaze','expression','ambient','motion','lip']},
    play(model,cmd,start){
      start();
      if (cmd.channel==='portrait') return true;
      return new Promise(resolve=>controls.push(resolve));
    }, stop(channel){stopped.push(channel); controls.shift()?.(true)}
  };
  const c=new Coordinator(adapter,r=>receipts.push(r),()=>100);
  let n=0;
  const cmd=(channel,extra={})=>({command_id:'c'+(++n),character_id:'role',turn_id:'t',source_event_id:'s',
    semantic_state:'idle',expression_intent:null,motion_intent:null,channel,outfit_id:'dress',
    presentation_generation:c.generation,expires_at:150,required_capabilities:[channel],
    priority:'dialogue',interrupt_policy:'replace',...extra});
  return {c,cmd,receipts,stopped};
}
test('text speaking and every semantic state can remain static; lips follow only the target playback',async()=>{
  const {c,cmd,receipts,stopped}=fixture(); await c.bind('role','dress');
  for(const semantic_state of states) assert.equal((await c.present(cmd('portrait',{semantic_state}))).status,'completed');
  assert.equal((await c.present(cmd('lip',{semantic_state:'speaking'}))).status,'unsupported');
  const lip=cmd('lip',{playback_id:'p'}),playing=c.present(lip);
  c.cancelPlayback('other'); assert.deepEqual(stopped,[]);
  c.cancelPlayback('p'); assert.equal((await playing).status,'interrupted');
  assert.deepEqual(receipts.filter(r=>r.command_id===lip.command_id).map(r=>r.status),['accepted','started','interrupted']);
  assert.equal((await c.present(lip)).status,'interrupted');
});
test('stop stays latched across sleep and rebinding, preferences and stale commands are enforced',async()=>{
  const {c,cmd}=fixture(); await c.bind('role','dress');
  const old=cmd('motion'),pending=c.present(old);
  c.stop(); assert.equal((await pending).status,'interrupted');
  c.suspend();await c.resume(); assert.equal((await c.present(old)).status,'stale_generation');
  assert.equal((await c.present(cmd('ambient',{priority:'ambient'}))).status,'interrupted');
  c.configure({reduceMotion:true,gaze:false,expressions:false});
  for(const channel of ['gaze','motion','ambient','expression'])
    assert.equal((await c.present(cmd(channel,{priority:'user'}))).status,'unsupported');
  assert.equal((await c.present(cmd('unknown'))).status,'unsupported');
  assert.equal((await c.present(cmd('portrait',{expires_at:100}))).status,'interrupted');
  assert.equal((await c.present(cmd('portrait',{priority:'user'}))).status,'completed');
  const oldRole=cmd('portrait');
  await c.bind('another','dress');
  assert.equal((await c.present(oldRole)).status,'stale_generation');
  assert.equal(c.binding.character_id,'another');
});
test('a lower priority does not displace a user gesture',async()=>{
  const {c,cmd}=fixture();await c.bind('role','dress');
  const gesture=c.present(cmd('motion',{priority:'user'}));
  assert.equal((await c.present(cmd('motion'))).reason,'occupied');
  c.stop(); assert.equal((await gesture).status,'interrupted');
});
test('changing character releases the old role while an outfit is decoding',async()=>{
  const staged=[],visible=new Set();
  const c=new Coordinator({
    prepare: id=>new Promise(resolve=>staged.push(()=>resolve({id}))),
    show: m=>visible.add(m.id),dispose: m=>visible.delete(m.id),stop(){}
  });
  const first=c.bind('roleA','one');staged.shift()();await first;
  const old=c.bind('roleA','two'),other=c.bind('roleB','three');
  assert.equal(visible.size,0);
  staged.pop()();assert.equal((await other).status,'completed');
  staged.shift()();assert.equal((await old).status,'stale_generation');
  assert.deepEqual([...visible],['three']);assert.equal(c.binding.character_id,'roleB');
});

test('resident command ledger bounds a long generation and never replays an expired command', async () => {
  let now=10, plays=0;
  const a={prepare:async()=>({}),show(){},dispose(){},stop(){},capabilities:()=>['portrait'],
    play:async (_m,_i,started)=>{plays++;started();return true;}};
  const c=new Coordinator(a,()=>{},()=>now,2);
  await c.bind('char','dress');
  const cmd=id=>({command_id:id,character_id:'char',presentation_generation:c.generation,outfit_id:'dress',
    expires_at:20,priority:'user',interrupt_policy:'replace',channel:'portrait',
    required_capabilities:['portrait'],semantic_state:'idle'});
  for(const id of ['a','b','a']) assert.equal((await c.present(cmd(id))).status,'completed');
  assert.equal((await c.present(cmd('c'))).reason,'command_capacity');
  assert.equal(plays,2);
  now=21;
  assert.equal((await c.present({...cmd('new'),expires_at:30})).status,'completed');
  assert.equal((await c.present(cmd('a'))).status,'interrupted');
  assert.equal(plays,3);
});
