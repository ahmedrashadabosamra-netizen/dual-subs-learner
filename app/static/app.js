"use strict";

const LANGS = {
  en: "English", ar: "العربية", fr: "Français", de: "Deutsch", es: "Español", it: "Italiano",
  tr: "Türkçe", ru: "Русский", ja: "日本語", ko: "한국어", zh: "中文",
};
const ACTIVE = ["queued", "transcribing", "translating"];
const WORD_RE = /[\p{L}\p{N}]+(?:['’\-][\p{L}\p{N}]+)*/gu;

const $ = (sel) => document.querySelector(sel);
const state = {
  video: null,        // current video (with segments)
  idx: -1,            // index of the segment being shown
  player: null,
  playerReady: false,
  autoPause: false,
  pausedAt: -1,       // segment index we already auto-paused at
  showTgt: true,
  saved: new Set(),   // lowercased saved words
  vocab: [],
  pollTimer: null,
  homeTimer: null,
  lastUserScroll: 0,
};

// ---------- helpers ----------

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function fmtTime(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const mm = h ? String(m).padStart(2, "0") : m;
  return (h ? h + ":" : "") + mm + ":" + String(s).padStart(2, "0");
}

async function api(path, options = {}) {
  const opts = { ...options, headers: { "Content-Type": "application/json", ...(options.headers || {}) } };
  if (opts.body && typeof opts.body !== "string") opts.body = JSON.stringify(opts.body);
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (_) { /* empty */ }
  if (!res.ok) throw new Error((data && data.detail) || `HTTP ${res.status}`);
  return data;
}

function statusLabel(v) {
  if (v.status === "ready") return "جاهز ✓";
  if (v.status === "error") return "حصلت مشكلة: " + v.message;
  return v.message || "جاري التجهيز…";
}

// ---------- routing ----------

function route() {
  const hash = location.hash || "#/";
  const [path, query] = hash.slice(1).split("?");
  const parts = path.split("/").filter(Boolean);
  clearInterval(state.homeTimer);
  clearTimeout(state.pollTimer);
  hideWordCard();
  for (const v of ["home", "watch", "vocab", "review", "practice"]) $(`#view-${v}`).hidden = true;
  stopClip();
  document.body.classList.toggle("watching", parts[0] === "watch");
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.remove("active"));

  if (parts[0] === "watch" && parts[1]) {
    const t = new URLSearchParams(query || "").get("t");
    showWatch(parts[1], t ? parseFloat(t) : null);
  } else if (parts[0] === "review") {
    pauseMain();
    $('[data-nav="review"]').classList.add("active");
    showReview();
  } else if (parts[0] === "practice" && parts[1]) {
    pauseMain();
    showPractice(parts[1]);
  } else if (parts[0] === "vocab") {
    pauseMain();
    $("#view-vocab").hidden = false;
    $('[data-nav="vocab"]').classList.add("active");
    renderVocab();
  } else {
    pauseMain();
    $("#view-home").hidden = false;
    $('[data-nav="home"]').classList.add("active");
    loadHome();
  }
}

function pauseMain() {
  if (state.player && state.playerReady) state.player.pauseVideo();
}

// ---------- home ----------

async function loadHome() {
  renderStats();
  const list = $("#video-list");
  let videos = [];
  try { videos = await api("/api/videos"); } catch (e) { list.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  if (!videos.length) {
    list.innerHTML = `<div class="empty">لسه مفيش فيديوهات. حط رابط يوتيوب فوق، أو اختار ملف من جهازك.</div>`;
  } else {
    list.innerHTML = videos.map((v) => `
      <a class="video-card" href="#/watch/${esc(v.id)}">
        ${v.kind === "local" ? `<div class="thumb-local">${/\.(mp3|m4a|wav|ogg|opus|flac|aac)$/i.test(v.media_path || "") ? "🎧" : "🎬"}</div>`
          : `<img src="https://i.ytimg.com/vi/${esc(v.id)}/mqdefault.jpg" alt="" loading="lazy" onerror="this.outerHTML='<div class=&quot;thumb-local&quot;>🎬</div>'">`}
        <div class="meta">
          <div class="title" dir="auto">${esc(v.title || v.id)}</div>
          <div class="state ${esc(v.status)}">${esc(statusLabel(v))}</div>
          ${v.known_ratio != null && v.status === "ready" ? `<div class="level" title="${v.new_words} كلمة جديدة عليك">${esc(v.level_label)} · ${Math.round(v.known_ratio * 100)}% كلمات معروفة</div>` : ""}
          ${v.status === "ready" ? `<span class="card-link" data-practice="${esc(v.id)}">تمرين ←</span>` : ""}
        </div>
        <button class="icon small delete" data-delete="${esc(v.id)}" title="امسح">✕</button>
      </a>`).join("");
  }
  if (videos.some((v) => ACTIVE.includes(v.status))) {
    state.homeTimer = setInterval(() => { if (!$("#view-home").hidden) refreshHomeStates(); }, 3000);
  }
}

async function refreshHomeStates() {
  const videos = await api("/api/videos").catch(() => null);
  if (!videos) return;
  for (const v of videos) {
    const card = document.querySelector(`[data-delete="${CSS.escape(v.id)}"]`)?.closest(".video-card");
    const el = card?.querySelector(".state");
    if (el) { el.textContent = statusLabel(v); el.className = "state " + v.status; }
  }
  if (!videos.some((v) => ACTIVE.includes(v.status))) clearInterval(state.homeTimer);
}

$("#video-list").addEventListener("click", async (e) => {
  const practiceId = e.target.closest("[data-practice]")?.dataset.practice;
  if (practiceId) { e.preventDefault(); location.hash = `#/practice/${practiceId}`; return; }
  const id = e.target.closest("[data-delete]")?.dataset.delete;
  if (!id) return;
  e.preventDefault();
  if (!confirm("تمسح الفيديو ده من القائمة؟")) return;
  await api(`/api/videos/${encodeURIComponent(id)}`, { method: "DELETE" });
  loadHome();
});

$("#add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = $("#add-error");
  err.hidden = true;
  const btn = $("#add-form button[type=submit]");
  btn.disabled = true;
  try {
    const r = await api("/api/videos", { method: "POST", body: { url: $("#url-input").value } });
    $("#url-input").value = "";
    autoGrow($("#url-input"));
    if (r.errors.length) { err.textContent = r.errors.join(" · "); err.hidden = false; }
    if (r.videos.length === 1 && !r.errors.length) location.hash = `#/watch/${r.videos[0].id}`;
    else loadHome();
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
  }
});

function autoGrow(el) {
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 160) + "px";
}
$("#url-input").addEventListener("input", (e) => autoGrow(e.target));
$("#url-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#add-form").requestSubmit(); }
});

// files on this computer: uploaded once into the app's data folder
$("#pick-file").addEventListener("click", () => $("#file-input").click());
$("#file-input").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const err = $("#add-error");
  err.hidden = true;
  const bar = $("#upload-progress");
  bar.hidden = false;
  try {
    const video = await new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `/api/local?name=${encodeURIComponent(file.name)}`);
      xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) bar.firstElementChild.style.width = (ev.loaded / ev.total) * 100 + "%"; };
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText); } catch (_) { /* empty */ }
        xhr.status < 300 ? resolve(data) : reject(new Error((data && data.detail) || `HTTP ${xhr.status}`));
      };
      xhr.onerror = () => reject(new Error("الرفع وقف. جرّب تاني."));
      xhr.send(file);
    });
    location.hash = `#/watch/${video.id}`;
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    bar.hidden = true;
    bar.firstElementChild.style.width = "0";
  }
});

// ---------- player ----------

async function ensurePlayer(videoId, startAt) {
  if (state.player && state.player.destroy) {
    try { state.player.destroy(); } catch (_) { /* already gone */ }
  }
  state.player = null;
  state.playerReady = false;
  const player = await createPlayer($("#player-area"), videoId, {
    startAt,
    onState: (playing) => { $("#btn-play").textContent = playing ? "❚❚" : "▶"; },
    onError: (msg) => showJobBanner(msg, null, false),
  });
  if (!state.video || state.video.id !== videoId) { player.destroy && player.destroy(); return; }
  state.player = player;
  state.playerReady = true;
  const speed = parseFloat($("#speed").value);
  if (speed !== 1) player.setPlaybackRate(speed);
}

function currentTime() {
  return state.player && state.playerReady && state.player.getCurrentTime ? state.player.getCurrentTime() : 0;
}

function seek(sec, play = true) {
  if (!state.playerReady) return;
  state.player.seekTo(Math.max(0, sec), true);
  state.pausedAt = -1;
  if (play) state.player.playVideo();
}

function togglePlay() {
  if (!state.playerReady) return;
  const playing = state.player.getPlayerState() === PS.PLAYING;
  if (playing) state.player.pauseVideo();
  else state.player.playVideo();
}

// ---------- watch ----------

async function showWatch(videoId, startAt) {
  $("#view-watch").hidden = false;
  $("#caption-src").textContent = "";
  $("#caption-tgt").textContent = "";
  $("#transcript-list").innerHTML = `<div class="loading">جاري التحميل</div>`;
  state.idx = -1;
  state.pausedAt = -1;
  try {
    state.video = await api(`/api/videos/${encodeURIComponent(videoId)}`);
  } catch (e) {
    $("#transcript-list").innerHTML = `<p class="error">${esc(e.message)}</p>`;
    return;
  }
  $("#watch-title").textContent = state.video.title || "النص";
  $("#watch-title").dir = "auto";
  renderTranscript();
  if (state.video.segments.length) setActive(0);
  updateJobBanner();
  ensurePlayer(videoId, startAt).catch((e) => showJobBanner(e.message, null, false));
  if (ACTIVE.includes(state.video.status)) schedulePoll();
}

function schedulePoll() {
  clearTimeout(state.pollTimer);
  state.pollTimer = setTimeout(pollVideo, 2000);
}

async function pollVideo() {
  if (!state.video || $("#view-watch").hidden) return;
  const id = state.video.id;
  const fresh = await api(`/api/videos/${encodeURIComponent(id)}`).catch(() => null);
  if (!fresh || !state.video || state.video.id !== id) return;
  const hadSegments = state.video.segments.length;
  state.video = fresh;
  if (!hadSegments && fresh.segments.length) {
    renderTranscript();
    state.idx = -1;
    setActive(0);
  } else {
    fresh.segments.forEach((s) => {
      const el = document.querySelector(`.line[data-idx="${s.idx}"] .tgt`);
      if (el && s.translation && el.classList.contains("pending")) {
        el.textContent = s.translation;
        el.classList.remove("pending");
      }
    });
  }
  if (state.idx >= 0) renderCaption(true);
  updateJobBanner();
  if (ACTIVE.includes(fresh.status)) schedulePoll();
}

function showJobBanner(message, progress, retry) {
  const b = $("#job-banner");
  b.hidden = false;
  b.classList.toggle("error", !!retry);
  $("#job-message").textContent = message;
  $("#job-progress").parentElement.hidden = progress == null;
  if (progress != null) $("#job-progress").style.width = Math.round(progress * 100) + "%";
  $("#job-retry").hidden = !retry;
}

function updateJobBanner() {
  const v = state.video;
  if (!v) return;
  if (v.status === "ready") $("#job-banner").hidden = true;
  else if (v.status === "error") showJobBanner("حصلت مشكلة: " + v.message, null, true);
  else showJobBanner(v.message || "جاري التجهيز…", v.progress, false);
}

$("#job-retry").addEventListener("click", async () => {
  if (!state.video) return;
  await api(`/api/videos/${encodeURIComponent(state.video.id)}/retry`, { method: "POST" }).catch(() => {});
  state.video.status = "queued";
  showJobBanner("جاري المحاولة تاني…", 0, false);
  schedulePoll();
});

function renderTranscript() {
  const list = $("#transcript-list");
  const segs = state.video.segments;
  if (!segs.length) {
    list.innerHTML = `<div class="loading">النص لسه بيتجهّز</div>`;
    return;
  }
  list.innerHTML = segs.map((s) => `
    <div class="line" data-idx="${s.idx}">
      <div class="t">${fmtTime(s.start)}</div>
      <div class="src">${esc(s.text)}</div>
      <div class="tgt ${s.translation ? "" : "pending"}" dir="auto">${esc(s.translation || "…")}</div>
    </div>`).join("");
}

$("#transcript-list").addEventListener("click", (e) => {
  const line = e.target.closest(".line");
  if (!line || !state.video) return;
  const seg = state.video.segments[+line.dataset.idx];
  if (seg) seek(seg.start);
});
$("#transcript-list").addEventListener("wheel", () => { state.lastUserScroll = Date.now(); }, { passive: true });

function findIndex(t) {
  const segs = state.video?.segments || [];
  let lo = 0, hi = segs.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (segs[mid].start <= t + 0.05) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans;
}

function renderCaption(onlyTranslation = false) {
  const seg = state.video?.segments[state.idx];
  if (!seg) return;
  if (!onlyTranslation) {
    let html = "", last = 0;
    for (const m of seg.text.matchAll(WORD_RE)) {
      html += esc(seg.text.slice(last, m.index));
      const w = m[0];
      const cls = state.saved.has(w.toLowerCase()) ? " saved" : isNewWord(w) ? " new" : "";
      html += `<span class="word${cls}" data-word="${esc(w)}">${esc(w)}</span>`;
      last = m.index + w.length;
    }
    html += esc(seg.text.slice(last));
    $("#caption-src").innerHTML = html;
    state.speaking = -1;
  }
  const tgt = $("#caption-tgt");
  tgt.innerHTML = renderTranslation(seg.translation || "…");
  tgt.classList.toggle("hidden-tgt", !state.showTgt);
}

// English terms kept inside the translation get their own direction (so "الـ API" reads right)
// and can be clicked like any other word.
const LATIN_RUN_RE = /[A-Za-z][\w.+#'’\-]*(?:\s+[A-Za-z0-9][\w.+#'’\-]*)*/g;
function renderTranslation(text) {
  let html = "", last = 0;
  for (const m of text.matchAll(LATIN_RUN_RE)) {
    html += esc(text.slice(last, m.index));
    html += `<bdi class="kept" data-word="${esc(m[0])}">${esc(m[0])}</bdi>`;
    last = m.index + m[0].length;
  }
  return html + esc(text.slice(last));
}

function setActive(idx) {
  if (idx === state.idx) return;
  state.idx = idx;
  hideWordCard();
  renderCaption();
  document.querySelector(".line.active")?.classList.remove("active");
  const line = document.querySelector(`.line[data-idx="${idx}"]`);
  if (line) {
    line.classList.add("active");
    if (!$("#transcript").hidden && Date.now() - state.lastUserScroll > 4000) line.scrollIntoView({ block: "center", behavior: "smooth" });
  }
}

function tick() {
  if (!state.video || $("#view-watch").hidden || !state.playerReady) return;
  const t = currentTime();
  const idx = findIndex(t);
  if (idx >= 0) {
    // auto-pause at the end of the sentence we were in
    if (state.autoPause && state.idx >= 0 && idx === state.idx + 1 && state.pausedAt !== state.idx) {
      const playing = state.player.getPlayerState() === PS.PLAYING;
      if (playing) {
        state.pausedAt = state.idx;
        state.player.pauseVideo();
        state.player.seekTo(state.video.segments[idx].start - 0.05, true);
        return;
      }
    }
    setActive(idx);
    followSpokenWord(t);
  } else if (state.video.segments.length && state.idx === -1) {
    setActive(0); // before the first sentence: show it already
  }
}
setInterval(tick, 150);

// Karaoke: guess the word being said from how far we are into the sentence (weighted by word length).
function followSpokenWord(t) {
  if (!state.settings || state.settings.karaoke === "0") return;
  const seg = state.video.segments[state.idx];
  const spans = $("#caption-src").querySelectorAll(".word");
  if (!seg || !spans.length) return;
  const frac = (t - seg.start) / Math.max(0.5, seg.end - seg.start);
  let target = -1;
  if (frac >= 0 && frac <= 1.02) {
    const lens = [...spans].map((s) => s.textContent.length + 1);
    const total = lens.reduce((a, b) => a + b, 0);
    let acc = 0;
    target = lens.length - 1;
    for (let i = 0; i < lens.length; i++) { acc += lens[i]; if (acc / total > frac) { target = i; break; } }
  }
  if (target === state.speaking) return;
  spans[state.speaking]?.classList.remove("speaking");
  spans[target]?.classList.add("speaking");
  state.speaking = target;
}

function stepSentence(delta) {
  const segs = state.video?.segments || [];
  if (!segs.length) return;
  const base = state.idx < 0 ? (delta > 0 ? -1 : 0) : state.idx;
  const next = Math.min(segs.length - 1, Math.max(0, base + delta));
  seek(segs[next].start);
}

function repeatSentence() {
  const seg = state.video?.segments[Math.max(state.idx, 0)];
  if (seg) seek(seg.start);
}

$("#btn-play").addEventListener("click", togglePlay);
$("#btn-prev").addEventListener("click", () => stepSentence(-1));
$("#btn-next").addEventListener("click", () => stepSentence(1));
$("#btn-repeat").addEventListener("click", repeatSentence);
$("#btn-autopause").addEventListener("click", toggleAutoPause);
$("#btn-toggle-tgt").addEventListener("click", toggleTranslation);
$("#btn-list").addEventListener("click", () => toggleTranscript());
$("#transcript-close").addEventListener("click", () => toggleTranscript(false));
$("#practice-link").addEventListener("click", () => { if (state.video) location.hash = `#/practice/${state.video.id}`; });
$("#retranslate").addEventListener("click", async () => {
  if (!state.video || !confirm("تترجم الفيديو ده من الأول بالإعدادات الحالية؟")) return;
  await api(`/api/videos/${encodeURIComponent(state.video.id)}/retry?retranslate=true`, { method: "POST" });
  state.video = await api(`/api/videos/${encodeURIComponent(state.video.id)}`);
  renderTranscript();
  renderCaption(true);
  updateJobBanner();
  schedulePoll();
});

function toggleTranscript(force) {
  const open = typeof force === "boolean" ? force : $("#transcript").hidden;
  $("#transcript").hidden = !open;
  $("#btn-list").classList.toggle("on", open);
  document.body.classList.toggle("list-open", open);
  if (open) document.querySelector(".line.active")?.scrollIntoView({ block: "center" });
}

// Controls fade away while you watch; moving the mouse brings them back.
let idleTimer = null;
function wake() {
  document.body.classList.remove("idle");
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    if (!document.querySelector(".controls:hover, #word-card:not([hidden]), #modal:not([hidden])")) document.body.classList.add("idle");
  }, 2500);
}
document.addEventListener("mousemove", wake);
document.addEventListener("keydown", wake);
$("#caption-tgt").addEventListener("click", (e) => {
  if (!state.showTgt) return toggleTranslation();
  const term = e.target.closest(".kept");
  if (term) openWordCard(term);
});
$("#speed").addEventListener("change", (e) => state.playerReady && state.player.setPlaybackRate(parseFloat(e.target.value)));
$("#btn-explain").addEventListener("click", explainSentence);

function toggleAutoPause() {
  state.autoPause = !state.autoPause;
  state.pausedAt = state.idx;
  $("#btn-autopause").classList.toggle("on", state.autoPause);
}

function toggleTranslation() {
  state.showTgt = !state.showTgt;
  $("#btn-toggle-tgt").classList.toggle("on", state.showTgt);
  $("#caption-tgt").classList.toggle("hidden-tgt", !state.showTgt);
}

document.addEventListener("keydown", (e) => {
  if ($("#view-watch").hidden || e.target.matches("input, select, textarea") || e.ctrlKey || e.metaKey || e.altKey) return;
  const actions = {
    " ": togglePlay, ArrowLeft: () => stepSentence(-1), ArrowRight: () => stepSentence(1),
    r: repeatSentence, a: toggleAutoPause, t: toggleTranslation, e: explainSentence, l: () => toggleTranscript(),
    Escape: () => { hideWordCard(); closeModal(); toggleTranscript(false); },
  };
  const fn = actions[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (fn) { e.preventDefault(); fn(); }
});

// ---------- word card ----------

let wordRequest = 0;

$("#caption-src").addEventListener("click", (e) => {
  const span = e.target.closest(".word");
  if (span) openWordCard(span);
});

async function openWordCard(span) {
  const seg = state.video?.segments[state.idx];
  if (!seg) return;
  if (state.playerReady) state.player.pauseVideo();
  document.querySelectorAll(".word.selected").forEach((w) => w.classList.remove("selected"));
  span.classList.add("selected");

  const word = span.dataset.word;
  const card = $("#word-card");
  $("#wc-word").textContent = word;
  $("#wc-pos").textContent = "";
  $("#wc-pos").hidden = true;
  $("#wc-body").innerHTML = `<div class="loading">بندوّر على المعنى</div>`;
  const saveBtn = $("#wc-save");
  saveBtn.disabled = true;
  saveBtn.textContent = state.saved.has(word.toLowerCase()) ? "محفوظة ✓" : "احفظ الكلمة";
  const knowBtn = $("#wc-known");
  const manual = knownState.manual.has(word.toLowerCase());
  knowBtn.textContent = manual ? "مش عارفها لسه" : isKnownWord(word) ? "معروفة ✓" : "أعرفها ✓";
  knowBtn.disabled = !manual && isKnownWord(word);
  knowBtn.onclick = async () => {
    await setKnown(word, !manual);
    hideWordCard();
    renderCaption();
  };
  card.hidden = false;
  positionCard(card, span);

  const req = ++wordRequest;
  try {
    const info = await api("/api/explain/word", { method: "POST", body: { word, sentence: seg.text, video_id: state.video.id } });
    if (req !== wordRequest) return;
    $("#wc-pos").textContent = info.pos;
    $("#wc-pos").hidden = !info.pos;
    $("#wc-body").innerHTML = `
      <div class="wc-meaning">${esc(info.meaning || "—")}</div>
      ${info.base_form && info.base_form.toLowerCase() !== word.toLowerCase() ? `<div class="wc-small">أصل الكلمة: <span dir="ltr">${esc(info.base_form)}</span></div>` : ""}
      ${info.explanation ? `<div class="wc-small">${esc(info.explanation)}</div>` : ""}
      ${(info.examples || []).map((x) => `<div class="wc-ex"><div class="s">${esc(x.source)}</div><div class="t">${esc(x.translation)}</div></div>`).join("")}`;
    positionCard(card, span);
    if (!state.saved.has(word.toLowerCase())) {
      saveBtn.disabled = false;
      saveBtn.onclick = () => saveWord(word, info, seg);
    }
  } catch (e) {
    if (req === wordRequest) $("#wc-body").innerHTML = `<p class="error">${esc(e.message)}</p>`;
  }
}

function positionCard(card, anchor) {
  const r = anchor.getBoundingClientRect();
  const w = card.offsetWidth, h = card.offsetHeight;
  let left = Math.min(Math.max(10, r.left + r.width / 2 - w / 2), window.innerWidth - w - 10);
  let top = r.bottom + 10;
  if (top + h > window.innerHeight - 10) top = Math.max(10, r.top - h - 10);
  card.style.left = left + "px";
  card.style.top = top + "px";
}

function hideWordCard() {
  $("#word-card").hidden = true;
  document.querySelectorAll(".word.selected").forEach((w) => w.classList.remove("selected"));
}
$("#wc-close").addEventListener("click", hideWordCard);
document.addEventListener("mousedown", (e) => {
  if (!$("#word-card").hidden && !e.target.closest("#word-card, .word")) hideWordCard();
});

async function saveWord(word, info, seg) {
  const btn = $("#wc-save");
  btn.disabled = true;
  try {
    await api("/api/vocab", {
      method: "POST",
      body: {
        word, meaning: info.meaning, pos: info.pos, base_form: info.base_form,
        sentence: seg.text, sentence_translation: seg.translation || "",
        video_id: state.video.id, time: seg.start, time_end: seg.end,
      },
    });
    btn.textContent = "محفوظة ✓";
    await loadVocab();
    renderCaption();
  } catch (e) {
    btn.disabled = false;
    alert(e.message);
  }
}

// ---------- sentence explanation ----------

async function explainSentence() {
  const seg = state.video?.segments[Math.max(state.idx, 0)];
  if (!seg) return;
  if (state.playerReady) state.player.pauseVideo();
  openModal(`<div class="ex-src">${esc(seg.text)}</div><div class="loading">بنشرح الجملة</div>`);
  try {
    const r = await api("/api/explain/sentence", { method: "POST", body: { sentence: seg.text, video_id: state.video.id } });
    $("#modal-body").innerHTML = `
      <div class="ex-src">${esc(seg.text)}</div>
      <div class="ex-block"><h4>الترجمة</h4>${esc(r.translation || seg.translation || "")}</div>
      ${r.explanation ? `<div class="ex-block"><h4>الشرح</h4>${esc(r.explanation)}</div>` : ""}
      ${(r.expressions || []).length ? `<div class="ex-block"><h4>تعبيرات مفيدة</h4>${r.expressions.map((x) => `<div class="ex-expr"><span>${esc(x.phrase)}</span><span>${esc(x.meaning)}</span></div>`).join("")}</div>` : ""}`;
  } catch (e) {
    $("#modal-body").insertAdjacentHTML("beforeend", `<p class="error">${esc(e.message)}</p>`);
    $("#modal-body .loading")?.remove();
  }
}

// ---------- modal ----------

function openModal(html) {
  $("#modal-body").innerHTML = html;
  $("#modal").hidden = false;
}
function closeModal() { $("#modal").hidden = true; }
$("#modal-close").addEventListener("click", closeModal);
$("#modal").addEventListener("mousedown", (e) => { if (e.target.id === "modal") closeModal(); });

// ---------- settings & Ollama status ----------

async function checkStatus() {
  const s = await api("/api/status").catch(() => null);
  const warn = $("#ollama-warning");
  if (s && !s.ollama_ok) {
    warn.innerHTML = `⚠ ${esc(s.error)} <span class="muted">(من غيره الترجمة مش هتشتغل. شوف ملف README.)</span>`;
    warn.hidden = false;
  } else if (s && !s.models.length) {
    warn.innerHTML = `⚠ مفيش نموذج متسطّب في Ollama. شغّل في الـ Terminal: <code dir="ltr">ollama pull qwen3:8b</code>`;
    warn.hidden = false;
  } else {
    warn.hidden = true;
  }
  if (s) state.settings = s.settings;
  return s;
}

$("#open-settings").addEventListener("click", async () => {
  openModal($("#settings-template").innerHTML);
  const s = await checkStatus();
  if (!s) return;
  const body = $("#modal-body");
  const model = body.querySelector('[name="model"]');
  const options = [`<option value="">تلقائي (أول نموذج متسطّب)</option>`]
    .concat(s.models.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`));
  if (s.settings.model && !s.models.includes(s.settings.model)) {
    options.push(`<option value="${esc(s.settings.model)}">${esc(s.settings.model)} (مش متسطّب)</option>`);
  }
  model.innerHTML = options.join("");
  for (const name of ["source_lang", "target_lang"]) {
    body.querySelector(`[name="${name}"]`).innerHTML =
      Object.entries(LANGS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  }
  for (const [k, v] of Object.entries(s.settings)) {
    const el = body.querySelector(`[name="${k}"]`);
    if (el) el.value = v;
  }
  body.querySelector("#settings-save").addEventListener("click", async () => {
    const data = {};
    body.querySelectorAll("[name]").forEach((el) => { data[el.name] = el.value; });
    await api("/api/settings", { method: "PUT", body: data });
    closeModal();
    await checkStatus();
    await loadKnown();
    if (!$("#view-watch").hidden) renderCaption();
    if (!$("#view-home").hidden) loadHome();
  });
});

// ---------- vocabulary ----------

async function loadVocab() {
  state.vocab = await api("/api/vocab").catch(() => []);
  state.saved = new Set();
  for (const v of state.vocab) {
    state.saved.add(v.word.toLowerCase());
    if (v.base_form) state.saved.add(v.base_form.toLowerCase());
  }
  $("#vocab-count").textContent = state.vocab.length;
}

async function renderVocab() {
  await loadVocab();
  const q = $("#vocab-search").value.trim().toLowerCase();
  const items = state.vocab.filter((v) => !q || [v.word, v.meaning, v.sentence].some((x) => (x || "").toLowerCase().includes(q)));
  const list = $("#vocab-list");
  if (!items.length) {
    list.innerHTML = `<div class="empty">${q ? "مفيش نتايج." : "لسه محفظتش كلمات. دوس على أي كلمة في الفيديو واحفظها."}</div>`;
    return;
  }
  list.innerHTML = items.map((v) => `
    <div class="vocab-item">
      <div class="w">${esc(v.word)} ${v.pos ? `<span class="pill">${esc(v.pos)}</span>` : ""}</div>
      <div class="m">${esc(v.meaning)}</div>
      ${v.sentence ? `<div class="s">${esc(v.sentence)}</div>` : ""}
      ${v.sentence_translation ? `<div class="muted" style="font-size:14px">${esc(v.sentence_translation)}</div>` : ""}
      <div class="actions">
        ${v.video_id ? `<a href="#/watch/${esc(v.video_id)}?t=${Math.floor(v.time || 0)}">▶ شوفها في الفيديو</a>` : ""}
        <span class="muted due-label">${dueLabel(v)}</span>
        <span class="spacer"></span>
        <button class="ghost" data-del-vocab="${v.id}">امسح</button>
      </div>
    </div>`).join("");
}

function dueLabel(v) {
  if (!v.last_review) return "جديدة";
  const days = (v.due - Date.now() / 1000) / 86400;
  if (days <= 0) return "عليها مراجعة";
  if (days < 1) return "مراجعة النهارده";
  return `المراجعة بعد ${Math.round(days)} يوم`;
}

$("#vocab-search").addEventListener("input", renderVocab);

// Anki: tab-separated, front = word + sentence, back = meaning + translation (File > Import in Anki)
$("#vocab-anki").addEventListener("click", () => {
  const clean = (s) => String(s ?? "").replace(/[\t\n\r]+/g, " ");
  const lines = ["#separator:tab", "#html:true", "#columns:Front\tBack"];
  for (const v of state.vocab) {
    const front = `<b>${esc(clean(v.word))}</b>` + (v.sentence ? `<br><i>${highlightWord(clean(v.sentence), v.word)}</i>` : "");
    const back = esc(clean(v.meaning)) + (v.sentence_translation ? `<br><span dir="rtl">${esc(clean(v.sentence_translation))}</span>` : "");
    lines.push(`${front}\t${back}`);
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" }));
  a.download = "my-words-anki.txt";
  a.click();
  URL.revokeObjectURL(a.href);
});
$("#vocab-list").addEventListener("click", async (e) => {
  const id = e.target.closest("[data-del-vocab]")?.dataset.delVocab;
  if (!id) return;
  await api(`/api/vocab/${id}`, { method: "DELETE" });
  renderVocab();
});

$("#vocab-export").addEventListener("click", () => {
  const cols = ["word", "meaning", "pos", "base_form", "sentence", "sentence_translation"];
  const quote = (s) => `"${String(s ?? "").replace(/"/g, '""')}"`;
  const csv = "\ufeff" + [cols.join(","), ...state.vocab.map((v) => cols.map((c) => quote(v[c])).join(","))].join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  a.download = "my-words.csv";
  a.click();
  URL.revokeObjectURL(a.href);
});

// ---------- start ----------

window.addEventListener("hashchange", route);
// (the app starts at the end of learn.js, once every script is loaded)
