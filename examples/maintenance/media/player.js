const webui = await new Promise((resolve, reject) => {
  const deadline = Date.now() + 10000;
  function check() {
    if (typeof window.acquireNexusWebUI === 'function') return resolve(window.acquireNexusWebUI());
    if (Date.now() >= deadline) return reject(new Error('网页桥未就绪'));
    window.setTimeout(check, 50);
  }
  check();
});
await webui.ready();
const container = document.querySelector('#players');
const status = document.querySelector('#status');
let selection = 0;
let asset = null;
let renewal = null;
const players = [createPlayer(), createPlayer()];

function report(text) {
  status.textContent = text;
}

function createPlayer() {
  return { element: null, load: 0, position: 0, paused: true, volume: 1, muted: false, failed: false };
}

async function currentIssue(chosen, version, recover, failedUrl = null) {
  const owner = asset;
  const selected = () => chosen === selection && asset === owner && owner.version === version;
  const requireSelected = () => { if (!selected()) throw new Error('视频已变更'); };
  requireSelected();
  if (recover && owner.issue && owner.issue.url !== failedUrl &&
      Date.now() / 1000 < owner.issue.expiresAtUnix) {
    return { issue: owner.issue, ref: owner.resourceRef };
  }
  const mayRepublish = recover && owner.issue && Date.now() / 1000 >= owner.issue.expiresAtUnix;
  // One publication owner per page/asset/business version. Do not put this
  // operation inside each player's error handler.
  if (renewal) return renewal;
  const operation = (async () => {
    let ref = owner.resourceRef;
    try {
      const issue = await webui.resource.url(ref, { mode: 'media' });
      requireSelected();
      if (!mayRepublish || issue.url !== failedUrl) return { issue, ref };
    } catch (error) {
      if (!selected() || !mayRepublish) throw error;
    }
    requireSelected();
    const refreshed = await webui.action.call('plugin.media.republish', { version });
    requireSelected();
    if (refreshed.version !== version) throw new Error('视频已变更');
    ref = refreshed.resourceRef;
    const issue = await webui.resource.url(ref, { mode: 'media' });
    requireSelected();
    return { issue, ref };
  })();
  renewal = operation;
  try {
    return await operation;
  } finally {
    if (renewal === operation) renewal = null;
  }
}

function active(player, element, chosen, load) {
  return chosen === selection && load === player.load && element === player.element;
}

function mount(player, issue, chosen) {
  const old = player.element;
  if (old) {
    player.volume = old.volume;
    player.muted = old.muted;
    if (!old.error) {
      if (!old.paused || old.readyState > 0) player.paused = old.paused;
      if (old.readyState > 0) player.position = old.currentTime;
    }
  }
  const load = ++player.load;
  const video = document.createElement('video');
  video.controls = true;
  video.preload = 'metadata';
  video.volume = player.volume;
  video.muted = player.muted;
  player.element = video;
  if (old) {
    old.pause();
    old.removeAttribute('src');
    old.load();
    old.replaceWith(video);
  } else container.append(video);
  const isCurrent = () => active(player, video, chosen, load);
  const ownsControls = () => chosen === selection && video === player.element;
  const rememberPosition = () => { if (ownsControls()) player.position = video.currentTime; };
  video.addEventListener('timeupdate', rememberPosition);
  video.addEventListener('seeking', rememberPosition);
  video.addEventListener('volumechange', () => {
    if (!ownsControls()) return;
    player.volume = video.volume;
    player.muted = video.muted;
  });
  // Queued play/pause events may describe a state already superseded by pause.
  const rememberPlayback = () => {
    if (ownsControls() && !video.error) player.paused = video.paused;
  };
  video.addEventListener('play', rememberPlayback);
  video.addEventListener('pause', rememberPlayback);
  video.addEventListener('loadedmetadata', async () => {
    if (!isCurrent()) return;
    video.currentTime = Math.min(player.position, Number.isFinite(video.duration) ? video.duration : 0);
    if (!player.paused) {
      try { await video.play(); }
      catch (error) {
        if (isCurrent() && !player.paused && error.name !== 'AbortError') {
          report(error.name === 'NotAllowedError' ? '请点击播放器继续播放' : '暂时无法播放，可重试');
        }
      }
    }
  }, { once: true });
  video.addEventListener('error', () => {
    if (!isCurrent()) return;
    if (player.failed || Date.now() / 1000 < issue.expiresAtUnix) {
      report('暂时无法播放，可重试');
      return;
    }
    player.failed = true;
    recover(player, chosen, load);
  });
  // abort/emptied from replacing an element are normal lifecycle events.
  video.src = issue.url;
  video.load();
}

async function recover(player, chosen, load) {
  const version = asset.version;
  try {
    const failedUrl = player.element?.currentSrc || player.element?.src || asset.url;
    const { issue, ref } = await currentIssue(chosen, version, true, failedUrl);
    if (chosen !== selection || player.load !== load) return;
    asset.resourceRef = ref;
    asset.url = issue.url;
    asset.issue = issue;
    mount(player, issue, chosen);
  } catch (error) {
    if (chosen === selection && player.load === load) report('暂时无法播放，可重试');
  }
}

async function loadAsset(retry) {
  if (retry && asset) {
    for (const player of players) {
      player.failed = false;
      // Explicit retries invalidate the previous attempt before any async work.
      const load = ++player.load;
      recover(player, selection, load);
    }
    return;
  }
  const chosen = ++selection;
  asset = null;
  renewal = null;
  for (const player of players) {
    const old = player.element;
    player.element = null;
    ++player.load;
    if (old) { old.pause(); old.removeAttribute('src'); old.load(); old.remove(); }
  }
  try {
    const result = await webui.state.get('plugin.media.asset');
    if (chosen !== selection) return;
    asset = result.snapshot.item;
    const { issue } = await currentIssue(chosen, asset.version, false);
    if (chosen !== selection) return;
    asset.url = issue.url;
    asset.issue = issue;
    for (const player of players) {
      player.position = 0;
      player.paused = true;
      player.failed = false;
      mount(player, issue, chosen);
    }
    report('可分别播放、拖动进度条并验证到期恢复');
  } catch (error) {
    if (chosen === selection) report('暂时无法播放，可重试');
  }
}

document.querySelector('#load').addEventListener('click', () => loadAsset(false));
document.querySelector('#retry').addEventListener('click', () => loadAsset(true));
document.querySelector('#pause').addEventListener('click', () => {
  for (const player of players) {
    player.paused = true;
    player.element?.pause();
  }
});
window.addEventListener('pagehide', () => {
  ++selection;
  for (const player of players) {
    ++player.load;
    player.element?.pause();
    player.element?.removeAttribute('src');
    player.element?.load();
  }
});

document.querySelector('#load').disabled = false;
document.querySelector('#retry').disabled = false;
document.querySelector('#pause').disabled = false;
