const assert = require('assert'), vm = require('vm');
const encode = value => Buffer.from(JSON.stringify(value)).toString('base64');
const microtasks = async () => { for (let i=0;i<12;i++) await Promise.resolve(); };
function page(capacity = 8) {
  let now = 0, sequence = 0, progress, failures = 0, flight = 0, flightBytes = 0, tasks = 0;
  const timers = new Map(), sent = [], receivers = [];
  const context = vm.createContext({
    performance:{now:() => now},
    addEventListener() {}, removeEventListener() {},
    btoa:value => Buffer.from(value,'binary').toString('base64'),
    atob:value => Buffer.from(value,'base64').toString('binary'),
    setTimeout(callback, ms) { const id=++sequence; timers.set(id,{callback,at:now+ms}); return id; },
    clearTimeout:id => timers.delete(id),
    nexusWebUIPostMessage(kind, messages) {
      const bytes = messages.reduce((sum,item) => sum+item[0].length,0);
      assert.ok(messages.length<=16 && bytes<=65536);
      assert.ok(flight+messages.length<=capacity && flightBytes+bytes<=capacity*65536);
      assert.ok(flight+messages.length<capacity || messages.at(-1)[2]==='end', 'native finish reserve lost');
      flight+=messages.length; flightBytes+=bytes;
      for (const [payload,key,latency] of messages) sent.push({kind,payload,key,latency,body:payload?JSON.parse(Buffer.from(payload,'base64')):null});
      return true;
    }
  });
  vm.runInContext('window=globalThis',context);
  const parameters = {sessionId:'s',documentId:'d',registerReceiver:(route,fn) => receivers[route]=fn,
    registerUpstream:fn => {progress=fn; fn(capacity,capacity*65536,capacity);return true;},
    communicationFailed:() => failures++};
  const receiver=vm.runInContext(sources[0],context)(parameters);
  const cleanup=vm.runInContext(sources[1],context)(parameters);
  function advance(ms) {
    now+=ms;
    for(let pass=0;pass<200;pass++) {
      const entry=[...timers].find(([,task]) => task.at<=now);
      if(!entry) return;
      timers.delete(entry[0]); tasks++; entry[1].callback();
    }
    throw new Error('timer spin');
  }
  function feedback() { flight=0;flightBytes=0;progress(capacity,capacity*65536,capacity); }
  function respond(message,result={connectionEpoch:1}) {
    receivers[0](encode({...message.body,messageType:'response',ok:true,result}));
  }
  async function ready() {const promise=context.__nexusWebUI.ready();advance(0);respond(sent.shift());await promise;feedback();}
  function dispose() {cleanup();receiver();assert.strictEqual(timers.size,0);}
  return {api:context.__nexusWebUI,transport:parameters.upstream,sent,timers,advance,feedback,respond,ready,dispose,
    grant:(items,bytes=items*65536) => progress(items,bytes,capacity),
    failures:() => failures, flight:() => flight, tasks:() => tasks};
}
async function startup() {
  const p=page(2);p.grant(0);
  const ready=p.api.ready();
  p.transport.reserveInteraction();
  p.transport.submit(encode({method:'interaction.update'}),'latest','@nexus.interaction','none');
  p.advance(0);assert.strictEqual(p.sent.length,0);
  p.grant(2);p.advance(0);assert.strictEqual(p.sent.length,1);
  assert.strictEqual(p.sent[0].body.method,'lifecycle.ready');p.respond(p.sent.shift());await ready;
  p.feedback();p.advance(0);assert.strictEqual(p.sent[0].body.method,'interaction.update');
  p.dispose();
}
async function coalescing() {
  const p=page();await p.ready();
  for(let index=0;index<5000;index++) p.transport.submit(encode({index}),'latest','same','none');
  assert.strictEqual(p.sent.length,0,'queue submitted synchronously');
  p.advance(0);assert.strictEqual(p.sent.length,1);assert.strictEqual(p.sent[0].body.index,4999);
  assert.strictEqual(p.flight(),1);assert.ok(p.tasks()<8);p.dispose();
}
async function unsent() {
  const p=page();await p.ready();p.grant(0);
  const result=p.api.action.call('write',{}, {timeoutMs:20}).catch(error => error.code);
  await microtasks();p.advance(21);assert.strictEqual(await result,'timeout');
  p.feedback();p.advance(0);assert.strictEqual(p.sent.length,0,'expired unsent write reached CEF');
  assert.strictEqual(p.failures(),0);p.dispose();
}
async function submitted() {
  const p=page();await p.ready();
  const result=p.api.action.call('write',{}, {timeoutMs:20}).catch(error => error.code);
  await microtasks();p.advance(0);assert.strictEqual(p.flight(),1);
  p.advance(21);assert.strictEqual(await result,'timeout');
  assert.strictEqual(p.flight(),1,'business timeout reclaimed submitted credit');
  p.feedback();assert.strictEqual(p.flight(),0);p.dispose();
}
async function waiters() {
  const p=page();await p.ready();const results=[];
  for(let index=0;index<32;index++) {
    results.push(p.api.action.call('wait',{}).catch(error => error.code));
    await microtasks();p.advance(0);p.feedback();
  }
  const before=p.timers.size;
  const failures=await Promise.all(Array.from({length:1000},() => p.api.action.call('overflow',{}).catch(error => error.code)));
  assert.ok(failures.every(code => code==='rate_limited'));assert.strictEqual(p.timers.size,before);
  assert.ok(before<=31);assert.strictEqual(p.sent.filter(item => item.body.method==='action.call').length,31);p.dispose();await Promise.all(results);
}
async function deadline() {
  const p=page();await p.ready();p.grant(0);
  p.transport.submit(encode({value:1}),'latest','same','none');p.advance(4999);
  p.transport.submit(encode({value:2}),'latest','same','none');p.advance(1);
  assert.strictEqual(p.failures(),1,'replacement reset the transport deadline');
  assert.strictEqual(p.timers.size,0);p.feedback();p.advance(0);assert.strictEqual(p.sent.length,0);
  assert.ok(p.tasks()<10);p.dispose();
}
async function finish() {
  for (const interactions of [false,true]) {
    const p=page();await p.ready();
    if(interactions) p.transport.reserveInteraction();
    for(let index=0;index<7;index++) {p.transport.submit(encode({index}),'latest','k'+index,'none');p.advance(0);}
    assert.strictEqual(p.flight(),7);
    for(let index=0;index<(interactions?2:3);index++) p.transport.submit(encode({index}),'latest','queued'+index,'none');
    if(interactions) p.transport.submit(encode({index:3}),'latest','@nexus.interaction','none');
    assert.throws(() => p.transport.submit(encode({index:4}),'latest','extra','none'),error => error.code==='rate_limited');
    p.transport.submit('','ordered','queued1','end');p.advance(0);
    assert.strictEqual(p.flight(),8);assert.strictEqual(p.sent.at(-1).latency,'end');p.dispose();
  }
}
async function causal() {
  const p=page();await p.ready();
  p.transport.submit(encode({phase:'begin'}),'ordered','operation','begin');
  p.transport.submit(encode({phase:'renew'}),'latest','operation','renew');
  p.advance(0);
  assert.strictEqual(p.sent[0].latency,'begin','latest overtook its queued begin');
  assert.strictEqual(p.sent[1].latency,'renew');p.dispose();
}
async function finish_requests() {
  for (const method of ['window.close','resource.cancelOperation']) {
    const p=page();await p.ready();
    for(let index=0;index<7;index++) {p.transport.submit(encode({index}),'latest','k'+index,'none');p.advance(0);}
    for(let index=0;index<3;index++) p.transport.submit(encode({index}),'latest','queued'+index,'none');
    const promise=method==='window.close'?p.api.window.close():p.api.resource.cancelOperation('operation');
    await microtasks();p.advance(0);
    const message=p.sent.at(-1);
    assert.strictEqual(message.body.method,method);assert.strictEqual(message.latency,'end');
    assert.strictEqual(p.flight(),8);p.respond(message,{cancelled:false});await promise;p.dispose();
  }
}
({startup,coalescing,unsent,submitted,waiters,deadline,finish,causal,finish_requests})[process.argv[2]]()
  .then(() => console.log(process.argv[2])).catch(error => {console.error(error);process.exit(1);});
