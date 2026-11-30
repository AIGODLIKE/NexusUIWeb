// Native batch/credit boundary for the existing SDK behavior fixtures. Tests
// pump zero-delay tasks explicitly; the delivered SDK still schedules them.
function connectUpstream(target, parameters) {
  const legacyPost = target.nexusWebUIPostMessage;
  const originalSet = target.setTimeout.bind(target);
  const originalClear = target.clearTimeout.bind(target);
  const readyTasks = new Map();
  const receipts = [];
  let progress;
  target.setTimeout = (callback, ms) => {
    if (ms !== 0) return originalSet(callback, ms);
    let id;
    id = originalSet(() => { readyTasks.delete(id); callback(); }, ms);
    readyTasks.set(id, callback);
    return id;
  };
  target.clearTimeout = id => { readyTasks.delete(id); originalClear(id); };
  parameters.registerUpstream = callback => { progress = callback; progress(8, 512 * 1024, 8); return true; };
  target.nexusWebUIPostMessage = (kind, messages) => {
    for (const [payload, key, latency] of messages) {
      if (legacyPost.call(target, payload, kind, key, latency) !== true) return false;
    }
    const receipt = () => { if (progress) progress(8, 512 * 1024, 8); };
    receipts.push(receipt);
    queueMicrotask(() => {
      const index = receipts.indexOf(receipt);
      if (index >= 0) { receipts.splice(index, 1); receipt(); }
    });
    return true;
  };
  target.flushUpstream = () => {
    for (let pass = 0; pass < 64; pass += 1) {
      while (receipts.length) receipts.shift()();
      const next = readyTasks.entries().next();
      if (next.done) return;
      const [id, callback] = next.value;
      target.clearTimeout(id);
      callback();
    }
    throw new Error('upstream task spin');
  };
  return parameters;
}
