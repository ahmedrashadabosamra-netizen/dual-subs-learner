"use strict";
// One small interface over two kinds of players: YouTube (iframe API) and files on this computer (<video>).
// Both expose: getCurrentTime, seekTo, playVideo, pauseVideo, getPlayerState, setPlaybackRate, destroy.

const PS = { PLAYING: 1, PAUSED: 2 };

let ytApiPromise = null;
function loadYouTubeApi() {
  if (ytApiPromise) return ytApiPromise;
  ytApiPromise = new Promise((resolve, reject) => {
    window.onYouTubeIframeAPIReady = () => resolve(window.YT);
    const s = document.createElement("script");
    s.src = "https://www.youtube.com/iframe_api";
    s.onerror = () => { ytApiPromise = null; reject(new Error("مقدرناش نحمّل مشغّل يوتيوب. اتأكد إن النت شغال.")); };
    document.head.appendChild(s);
  });
  return ytApiPromise;
}

class Html5Player {
  constructor(container, src, { startAt = 0, onState, onError, controls = true } = {}) {
    const v = document.createElement("video");
    v.src = src;
    v.controls = controls;
    v.playsInline = true;
    v.preload = "metadata";
    if (startAt) v.addEventListener("loadedmetadata", () => { v.currentTime = startAt; }, { once: true });
    v.addEventListener("play", () => onState && onState(true));
    v.addEventListener("pause", () => onState && onState(false));
    v.addEventListener("error", () => onError && onError("مقدرناش نشغّل الملف ده. يمكن المتصفح مش بيدعم نوعه."));
    container.appendChild(v);
    this.v = v;
  }
  getCurrentTime() { return this.v.currentTime; }
  seekTo(t) { this.v.currentTime = Math.max(0, t); }
  playVideo() { this.v.play().catch(() => {}); }
  pauseVideo() { this.v.pause(); }
  getPlayerState() { return this.v.paused ? PS.PAUSED : PS.PLAYING; }
  setPlaybackRate(r) { this.v.playbackRate = r; }
  destroy() { this.v.pause(); this.v.removeAttribute("src"); this.v.load(); this.v.remove(); }
}

const isLocalId = (id) => String(id).startsWith("local_");

// Creates a player inside `container` (emptied first). Resolves once it can be controlled.
async function createPlayer(container, videoId, { startAt = 0, onState, onError, controls = true } = {}) {
  container.innerHTML = "";
  if (isLocalId(videoId)) {
    return new Html5Player(container, `/media/${encodeURIComponent(videoId)}`, { startAt, onState, onError, controls });
  }
  const YT = await loadYouTubeApi();
  const el = document.createElement("div");
  container.appendChild(el);
  return new Promise((resolve) => {
    const p = new YT.Player(el, {
      videoId,
      playerVars: {
        rel: 0, modestbranding: 1, cc_load_policy: 0, iv_load_policy: 3, playsinline: 1,
        start: Math.floor(startAt || 0), controls: controls ? 1 : 0,
      },
      events: {
        onReady: () => resolve(p),
        onStateChange: (ev) => onState && onState(ev.data === YT.PlayerState.PLAYING),
        onError: (ev) => onError && onError(`يوتيوب مش سامح يشغّل الفيديو ده هنا (كود ${ev.data}).`),
      },
    });
  });
}

// A short clip (used by review cards and practice): plays [start, end] then stops.
const clip = { container: null, videoId: null, player: null, end: 0, timer: null };

async function playClip(container, videoId, start, end) {
  clearInterval(clip.timer);
  if (clip.container !== container || clip.videoId !== videoId || !clip.player || !container.firstChild) {
    stopClip();
    clip.container = container;
    clip.videoId = videoId;
    clip.player = await createPlayer(container, videoId, { startAt: start, controls: false });
  }
  const p = clip.player;
  clip.end = end;
  p.seekTo(start, true);
  p.playVideo();
  clip.timer = setInterval(() => {
    if (p.getCurrentTime() >= clip.end) { p.pauseVideo(); clearInterval(clip.timer); }
  }, 100);
}

function stopClip() {
  clearInterval(clip.timer);
  if (clip.player && clip.player.destroy) {
    try { clip.player.destroy(); } catch (_) { /* already gone */ }
  }
  if (clip.container) clip.container.innerHTML = "";
  clip.player = clip.container = clip.videoId = null;
}
