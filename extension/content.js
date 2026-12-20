// Dual Subs Learner: shows the site's subtitle in English (clickable words) with a translation under it.
// - Netflix / Prime Video / Disney+: reads the subtitle the site is showing and translates each line live.
// - YouTube: asks the app for the whole video (better, with context); until it's ready, works like the others.
(() => {
  "use strict";
  if (window.__dslLoaded) return;
  window.__dslLoaded = true;

  const SITES = [
    { name: "netflix", host: /(^|\.)netflix\.com$/, captions: ".player-timedtext", lines: ".player-timedtext-text-container" },
    { name: "youtube", host: /(^|\.)youtube\.com$/, captions: ".ytp-caption-window-container", lines: ".ytp-caption-segment", full: true },
    { name: "prime", host: /(^|\.)(primevideo|amazon)\.(com|co\.uk)$/, captions: ".atvwebplayersdk-captions-overlay", lines: ".atvwebplayersdk-captions-text" },
    { name: "disney", host: /(^|\.)disneyplus\.com$/, captions: ".dss-subtitle-renderer-wrapper", lines: ".dss-subtitle-renderer-line" },
  ];
  const site = SITES.find((s) => s.host.test(location.hostname));
  if (!site) return;

  const settings = { enabled: true, showTranslation: true, waitForTranslation: false, youtubeFull: true };
  const state = {
    line: "",            // English line on screen
    history: [],         // previous lines (context for the translator)
    cache: new Map(),    // English line -> translation
    pending: new Set(),
    known: new Set(),
    saved: new Set(),
    offline: false,
    pausedByUs: false,
    yt: { id: null, video: null, polling: null }, // YouTube full mode
  };

  // ---------- talking to the app (through background.js) ----------

  function api(path, method = "GET", body) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage({ type: "api", path, method, body }, (r) => resolve(r || { ok: false, error: "no reply" }));
      } catch (e) {
        resolve({ ok: false, error: String(e) }); // extension was reloaded: page needs a refresh
      }
    });
  }

  async function loadWords() {
    const [w, v] = await Promise.all([api("/api/words"), api("/api/vocab")]);
    state.offline = !w.ok && !!w.offline;
    if (w.ok) state.known = new Set([...w.data.common, ...w.data.known]);
    if (v.ok) state.saved = new Set(v.data.flatMap((x) => [x.word.toLowerCase(), (x.base_form || "").toLowerCase()]).filter(Boolean));
  }

  // ---------- helpers ----------

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const WORD_RE = /[A-Za-z]+(?:['’\-][A-Za-z]+)*/g;
  const LATIN_RUN_RE = /[A-Za-z][\w.+#'’\-]*(?:\s+[A-Za-z0-9][\w.+#'’\-]*)*/g;

  function forms(word) {
    let w = word.toLowerCase().replace("’", "'");
    const out = new Set([w]);
    if (w.endsWith("'s")) { w = w.slice(0, -2); out.add(w); }
    for (const [suf, rep] of [["ies", "y"], ["ied", "y"], ["es", ""], ["s", ""], ["ed", ""], ["ed", "e"], ["ing", ""], ["ing", "e"], ["ly", ""], ["er", ""], ["est", ""]]) {
      if (w.endsWith(suf) && w.length - suf.length >= 3) {
        const base = w.slice(0, -suf.length) + rep;
        out.add(base);
        if (base.length >= 3 && base.at(-1) === base.at(-2)) out.add(base.slice(0, -1));
      }
    }
    return out;
  }
  const isKnown = (w) => [...forms(w)].some((f) => state.known.has(f));

  const video = () => {
    const all = [...document.querySelectorAll("video")];
    return all.find((v) => v.offsetWidth > 200 && !v.paused) || all.find((v) => v.offsetWidth > 200) || all[0] || null;
  };

  // ---------- overlay ----------

  let overlay = null;
  function ensureOverlay() {
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.id = "dsl-overlay";
      overlay.innerHTML = `<div class="dsl-box" hidden><div class="dsl-src"></div><div class="dsl-tgt"></div><div class="dsl-note" hidden></div></div>`;
      overlay.addEventListener("click", onOverlayClick);
    }
    const parent = document.fullscreenElement || document.body;
    if (overlay.parentElement !== parent) parent.appendChild(overlay);
    const card = document.getElementById("dsl-card");
    if (card && card.parentElement !== parent) parent.appendChild(card);
    return overlay;
  }

  function renderSource(text) {
    let html = "", last = 0;
    for (const m of text.matchAll(WORD_RE)) {
      html += esc(text.slice(last, m.index));
      const w = m[0], lw = w.toLowerCase();
      const cls = state.saved.has(lw) ? " dsl-saved" : w.length >= 3 && state.known.size && !isKnown(w) ? " dsl-new" : "";
      html += `<span class="dsl-word${cls}" data-word="${esc(w)}">${esc(w)}</span>`;
      last = m.index + w.length;
    }
    return html + esc(text.slice(last));
  }

  function renderTranslation(text) {
    let html = "", last = 0;
    for (const m of text.matchAll(LATIN_RUN_RE)) {
      html += esc(text.slice(last, m.index)) + `<bdi class="dsl-kept">${esc(m[0])}</bdi>`;
      last = m.index + m[0].length;
    }
    return html + esc(text.slice(last));
  }

  function show(text, translation) {
    const o = ensureOverlay();
    const box = o.firstElementChild;
    if (!text) { box.hidden = true; return; }
    box.hidden = false;
    box.querySelector(".dsl-src").innerHTML = renderSource(text);
    const tgt = box.querySelector(".dsl-tgt");
    tgt.innerHTML = translation ? renderTranslation(translation) : "…";
    tgt.classList.toggle("dsl-wait", !translation);
    tgt.classList.toggle("dsl-hidden", !settings.showTranslation);
    const note = box.querySelector(".dsl-note");
    note.hidden = !state.offline;
    note.textContent = state.offline ? "تطبيق Dual Subs Learner مش شغال على جهازك، فمفيش ترجمة. شغّله وحدّث الصفحة." : "";
  }

  // ---------- live mode: read the site's subtitle ----------

  let nativeStyle = null;
  function hideNative(hide) {
    if (!nativeStyle) {
      nativeStyle = document.createElement("style");
      document.documentElement.appendChild(nativeStyle);
    }
    nativeStyle.textContent = hide ? `${site.captions} { opacity: 0 !important; }` : "";
  }

  function readSiteLine() {
    const parts = [...document.querySelectorAll(site.lines)].map((el) => el.innerText || el.textContent || "");
    return parts.join(" ").replace(/\s+/g, " ").trim();
  }

  async function translate(text) {
    if (state.cache.has(text)) return state.cache.get(text);
    if (state.pending.has(text) || state.offline) return null;
    state.pending.add(text);
    const r = await api("/api/translate/line", "POST", { text, context: state.history.slice(-3) });
    state.pending.delete(text);
    if (r.ok && r.data.translation) {
      state.cache.set(text, r.data.translation);
      return r.data.translation;
    }
    if (r.offline) state.offline = true;
    return null;
  }

  async function onNewLine(text) {
    if (state.line) state.history.push(state.line);
    state.history = state.history.slice(-6);
    state.line = text;
    const cached = state.cache.get(text);
    show(text, cached);
    if (cached || !text) return;
    const v = video();
    if (settings.waitForTranslation && v && !v.paused) {
      v.pause();
      state.pausedByUs = true;
    }
    const tr = await translate(text);
    if (state.line === text) show(text, tr);
    if (state.pausedByUs && state.line === text) {
      state.pausedByUs = false;
      const vv = video();
      if (vv) vv.play().catch(() => {});
    }
  }

  // ---------- YouTube full mode: the app prepares the whole video ----------

  function youtubeId() {
    if (site.name !== "youtube" || location.pathname !== "/watch") return null;
    return new URLSearchParams(location.search).get("v");
  }

  async function startYouTube(id) {
    clearInterval(state.yt.polling);
    state.yt = { id, video: null, polling: null };
    if (!id || state.offline || !settings.youtubeFull) return;
    const r = await api("/api/videos", "POST", { url: id });
    if (!r.ok) return;
    const poll = async () => {
      if (state.yt.id !== id) return;
      const v = await api(`/api/videos/${encodeURIComponent(id)}`);
      if (!v.ok) return;
      const ready = v.data.segments.length && v.data.segments.every((s) => s.translation);
      if (ready || v.data.status === "error") {
        clearInterval(state.yt.polling);
        if (ready) state.yt.video = v.data;
      }
    };
    state.yt.polling = setInterval(poll, 4000);
    poll();
  }

  function youtubeLine() {
    const segs = state.yt.video && state.yt.video.segments;
    const v = video();
    if (!segs || !v) return null;
    const t = v.currentTime;
    let lo = 0, hi = segs.length - 1, ans = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (segs[mid].start <= t + 0.05) { ans = mid; lo = mid + 1; } else hi = mid - 1;
    }
    const seg = segs[ans];
    if (!seg || t > seg.end + 1.5) return { text: "", translation: "" };
    return { text: seg.text, translation: seg.translation, seg };
  }

  // ---------- main loop ----------

  let lastUrl = location.href;
  function tick() {
    if (location.href !== lastUrl) {
      lastUrl = location.href;
      state.line = "";
      state.history = [];
      if (site.full) startYouTube(youtubeId());
    }
    if (!settings.enabled) { hideNative(false); if (overlay) overlay.firstElementChild.hidden = true; return; }
    if (document.getElementById("dsl-card")) return; // keep the line still while the word card is open

    const full = site.full && state.yt.video && state.yt.video.id === youtubeId() ? youtubeLine() : null;
    if (full) {
      hideNative(true);
      if (full.text !== state.line) { state.line = full.text; state.segment = full.seg; show(full.text, full.translation); }
      return;
    }
    const text = readSiteLine();
    hideNative(!!text);
    if (text !== state.line) onNewLine(text);
  }

  // ---------- word card ----------

  function closeCard() {
    document.getElementById("dsl-card")?.remove();
    overlay?.querySelectorAll(".dsl-selected").forEach((e) => e.classList.remove("dsl-selected"));
  }

  async function onOverlayClick(e) {
    const span = e.target.closest(".dsl-word");
    if (!span) return;
    e.stopPropagation();
    const v = video();
    if (v && !v.paused) v.pause();
    closeCard();
    span.classList.add("dsl-selected");
    const word = span.dataset.word;
    const sentence = state.line;
    const translation = state.cache.get(sentence) || (state.yt.video && overlay.querySelector(".dsl-tgt").textContent) || "";
    const card = document.createElement("div");
    card.id = "dsl-card";
    card.innerHTML = `<div class="dsl-head"><b>${esc(word)}</b><button class="dsl-x">✕</button></div><div class="dsl-body"><div class="dsl-loading">بندوّر على المعنى…</div></div>`;
    (document.fullscreenElement || document.body).appendChild(card);
    const r = span.getBoundingClientRect();
    card.style.left = Math.min(Math.max(10, r.left + r.width / 2 - 160), window.innerWidth - 340) + "px";
    card.style.top = Math.max(10, r.top - 12 - 260) + "px";
    card.querySelector(".dsl-x").onclick = closeCard;
    card.addEventListener("click", (ev) => ev.stopPropagation());

    const ytId = state.yt.video ? state.yt.video.id : null;
    const res = await api("/api/explain/word", "POST", { word, sentence, video_id: ytId });
    if (!document.body.contains(card) && !document.fullscreenElement?.contains(card)) return;
    const body = card.querySelector(".dsl-body");
    if (!res.ok) { body.innerHTML = `<div class="dsl-small">${esc(res.error)}</div>`; return; }
    const info = res.data;
    const saved = state.saved.has(word.toLowerCase());
    body.innerHTML = `
      <div class="dsl-meaning">${esc(info.meaning || "—")}</div>
      ${info.pos ? `<div class="dsl-small">${esc(info.pos)}${info.base_form && info.base_form.toLowerCase() !== word.toLowerCase() ? ` · <bdi>${esc(info.base_form)}</bdi>` : ""}</div>` : ""}
      ${info.explanation ? `<div class="dsl-small">${esc(info.explanation)}</div>` : ""}
      ${(info.examples || []).slice(0, 1).map((x) => `<div class="dsl-ex"><div>${esc(x.source)}</div><div class="dsl-small">${esc(x.translation)}</div></div>`).join("")}
      <div class="dsl-btns">
        <button class="dsl-btn dsl-save" ${saved ? "disabled" : ""}>${saved ? "محفوظة ✓" : "احفظ الكلمة"}</button>
        <button class="dsl-btn dsl-ghost dsl-known">أعرفها ✓</button>
      </div>`;
    body.querySelector(".dsl-save").onclick = async (ev) => {
      ev.target.disabled = true;
      const seg = state.segment;
      const r2 = await api("/api/vocab", "POST", {
        word, meaning: info.meaning, pos: info.pos, base_form: info.base_form, sentence, sentence_translation: translation,
        video_id: ytId, time: seg ? seg.start : null, time_end: seg ? seg.end : null,
      });
      ev.target.textContent = r2.ok ? "محفوظة ✓" : r2.error;
      if (r2.ok) { state.saved.add(word.toLowerCase()); show(state.line, state.cache.get(state.line) || translation); }
    };
    body.querySelector(".dsl-known").onclick = async () => {
      await api("/api/words/known", "POST", { word, known: true });
      state.known.add(word.toLowerCase());
      closeCard();
      show(state.line, state.cache.get(state.line) || translation);
    };
  }

  document.addEventListener("click", (e) => { if (!e.target.closest("#dsl-card, #dsl-overlay")) closeCard(); }, true);

  // Alt+T: hide/show the translation · Alt+O: overlay on/off · Esc: close the word card
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeCard();
    if (!e.altKey) return;
    if (e.code === "KeyT") { e.preventDefault(); chrome.storage.sync.set({ showTranslation: !settings.showTranslation }); }
    if (e.code === "KeyO") { e.preventDefault(); chrome.storage.sync.set({ enabled: !settings.enabled }); }
  }, true);

  // ---------- settings ----------

  chrome.storage.sync.get(settings, (s) => {
    Object.assign(settings, s);
    loadWords().then(() => {
      if (site.full) startYouTube(youtubeId());
      setInterval(tick, 200);
    });
  });
  chrome.storage.onChanged.addListener((changes) => {
    for (const [k, v] of Object.entries(changes)) settings[k] = v.newValue;
    if (state.line) show(state.line, state.cache.get(state.line) || (state.yt.video ? overlay.querySelector(".dsl-tgt").textContent : null));
    if (changes.enabled && settings.enabled) { state.offline = false; loadWords(); }
  });
})();
