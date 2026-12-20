"use strict";
// Learning tools: known words, spaced-repetition review, practice from a video, and stats.

// ---------- known words ----------

const knownState = { set: new Set(), manual: new Set() };

async function loadKnown() {
  const r = await api("/api/words").catch(() => ({ common: [], known: [] }));
  knownState.manual = new Set(r.known);
  knownState.set = new Set([...r.common, ...r.known]);
}

// plays -> play, studied -> study, running -> run (same rules as the server)
function wordForms(word) {
  let w = word.toLowerCase().replace("’", "'");
  const out = new Set([w]);
  if (w.endsWith("'s")) { w = w.slice(0, -2); out.add(w); }
  const rules = [["ies", "y"], ["ied", "y"], ["es", ""], ["s", ""], ["ed", ""], ["ed", "e"], ["ing", ""], ["ing", "e"], ["ly", ""], ["er", ""], ["est", ""]];
  for (const [suf, rep] of rules) {
    if (w.endsWith(suf) && w.length - suf.length >= 3) {
      const base = w.slice(0, -suf.length) + rep;
      out.add(base);
      if (base.length >= 3 && base.at(-1) === base.at(-2)) out.add(base.slice(0, -1));
    }
  }
  return out;
}

function isKnownWord(word) {
  for (const f of wordForms(word)) if (knownState.set.has(f)) return true;
  return false;
}

function isNewWord(word) {
  if (word.length < 3 || /\d/.test(word) || !/^[A-Za-z'’\-]+$/.test(word)) return false;
  return !isKnownWord(word) && !state.saved.has(word.toLowerCase());
}

async function setKnown(word, known) {
  await api("/api/words/known", { method: "POST", body: { word, known } });
  const w = word.toLowerCase();
  if (known) { knownState.set.add(w); knownState.manual.add(w); }
  else { knownState.set.delete(w); knownState.manual.delete(w); }
}

// ---------- review ----------

const review = { cards: [], i: 0, shown: false, counts: null };

async function showReview() {
  $("#view-review").hidden = false;
  const r = await api("/api/review").catch((e) => ({ error: e.message }));
  if (r.error) { $("#review-box").innerHTML = `<p class="error">${esc(r.error)}</p>`; return; }
  review.cards = r.cards;
  review.counts = r.counts;
  review.i = 0;
  renderReviewCard();
}

function highlightWord(sentence, word) {
  if (!sentence) return "";
  const re = new RegExp(`\\b(${word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\w*)`, "i");
  const m = sentence.match(re);
  if (!m) return esc(sentence);
  return esc(sentence.slice(0, m.index)) + `<mark>${esc(m[0])}</mark>` + esc(sentence.slice(m.index + m[0].length));
}

function renderReviewCard() {
  const box = $("#review-box");
  stopClip();
  const card = review.cards[review.i];
  updateReviewBadge(review.cards.length - review.i);
  if (!card) {
    const c = review.counts || {};
    box.innerHTML = `
      <div class="review-done">
        <div class="big">✓</div>
        <h2>${review.cards.length ? "خلصت المراجعة!" : "مفيش كلمات عليها مراجعة دلوقتي"}</h2>
        <p class="muted">${c.total ? `عندك ${c.total} كلمة محفوظة، منهم ${c.mature || 0} ثابتين في دماغك.` : "احفظ كلمات من الفيديوهات وهتظهرلك هنا في الوقت المناسب."}</p>
        <a href="#/" class="ghost-link">ارجع للفيديوهات</a>
      </div>`;
    return;
  }
  review.shown = false;
  const left = review.cards.length - review.i;
  box.innerHTML = `
    <div class="review-top"><span class="muted">فاضل ${left}</span><span class="pill">${card.reps ? "مراجعة" : "جديدة"}</span></div>
    <div class="review-card">
      <div class="rc-word" dir="ltr">${esc(card.word)}</div>
      ${card.sentence ? `<div class="rc-sentence" dir="ltr">${highlightWord(card.sentence, card.word)}</div>` : ""}
      ${card.video_id ? `<button class="ghost small-btn" id="rc-listen">▶ اسمعها من الفيديو</button><div id="rc-clip" class="rc-clip"></div>` : ""}
      <div id="rc-answer" class="rc-answer" hidden>
        <div class="rc-meaning">${esc(card.meaning || "—")}</div>
        ${card.pos || card.base_form ? `<div class="muted">${esc(card.pos)}${card.base_form && card.base_form.toLowerCase() !== card.word.toLowerCase() ? ` · <span dir="ltr">${esc(card.base_form)}</span>` : ""}</div>` : ""}
        ${card.sentence_translation ? `<div class="rc-tr">${renderTranslation(card.sentence_translation)}</div>` : ""}
      </div>
    </div>
    <div id="rc-actions" class="rc-actions">
      <button class="primary" id="rc-show">اظهر الإجابة <span class="key">Space</span></button>
    </div>`;
  $("#rc-show").onclick = revealAnswer;
  const listen = $("#rc-listen");
  if (listen) listen.onclick = () => playCardClip(card);
}

function playCardClip(card) {
  const box = $("#rc-clip");
  box.classList.add("on");
  const start = Math.max(0, (card.time || 0) - 0.3);
  const end = card.time_end || start + 6;
  playClip(box, card.video_id, start, end).catch((e) => { box.textContent = e.message; });
}

function revealAnswer() {
  if (review.shown) return;
  const card = review.cards[review.i];
  review.shown = true;
  $("#rc-answer").hidden = false;
  const p = card.preview || {};
  const labels = [[1, "نسيتها", "again"], [2, "صعبة", "hard"], [3, "كويس", "good"], [4, "سهلة", "easy"]];
  $("#rc-actions").innerHTML = labels.map(([g, text, cls]) =>
    `<button class="grade ${cls}" data-grade="${g}"><span>${text}</span><small>${esc(p[g] || "")}</small><span class="key">${g}</span></button>`).join("");
  $("#rc-actions").querySelectorAll("[data-grade]").forEach((b) => { b.onclick = () => gradeCard(+b.dataset.grade); });
}

async function gradeCard(grade) {
  const card = review.cards[review.i];
  if (!card || !review.shown) return;
  review.shown = false;
  await api(`/api/vocab/${card.id}/review`, { method: "POST", body: { grade } }).catch(() => {});
  if (grade === 1) review.cards.push({ ...card, reps: 0, preview: card.preview }); // see it again today
  review.i++;
  renderReviewCard();
}

function updateReviewBadge(n) {
  const b = $("#review-count");
  b.textContent = n;
  b.hidden = !n;
}

async function refreshReviewBadge() {
  const r = await api("/api/stats").catch(() => null);
  if (r) updateReviewBadge(r.review.due_now);
  return r;
}

document.addEventListener("keydown", (e) => {
  if ($("#view-review").hidden || e.target.matches("input, select, textarea") || e.ctrlKey || e.metaKey) return;
  if (e.key === " " || e.key === "Enter") { e.preventDefault(); if (!review.shown) revealAnswer(); }
  else if (["1", "2", "3", "4"].includes(e.key) && review.shown) { e.preventDefault(); gradeCard(+e.key); }
  else if (e.key.toLowerCase() === "p") { const c = review.cards[review.i]; if (c && c.video_id) playCardClip(c); }
});

// ---------- practice ----------

const practice = { video: null, items: [], i: 0, mode: "cloze", score: 0, answered: false };

async function showPractice(videoId) {
  $("#view-practice").hidden = false;
  const box = $("#practice-box");
  box.innerHTML = `<div class="loading">بنجهّز التمرين</div>`;
  try {
    practice.video = await api(`/api/videos/${encodeURIComponent(videoId)}`);
    practice.items = await api(`/api/videos/${encodeURIComponent(videoId)}/practice`);
  } catch (e) {
    box.innerHTML = `<p class="error">${esc(e.message)}</p>`;
    return;
  }
  $("#practice-title").textContent = practice.video.title || "";
  practice.i = 0;
  practice.score = 0;
  renderPractice();
}

function setPracticeMode(mode) {
  practice.mode = mode;
  document.querySelectorAll("[data-pmode]").forEach((b) => b.classList.toggle("on", b.dataset.pmode === mode));
  practice.i = 0;
  practice.score = 0;
  renderPractice();
}
document.querySelectorAll("[data-pmode]").forEach((b) => { b.onclick = () => setPracticeMode(b.dataset.pmode); });

function renderPractice() {
  const box = $("#practice-box");
  stopClip();
  const it = practice.items[practice.i];
  practice.answered = false;
  if (!practice.items.length) {
    box.innerHTML = `<div class="empty">الفيديو ده لسه مفيهوش جمل مترجمة كفاية للتمرين.</div>`;
    return;
  }
  if (!it) {
    const total = practice.items.length;
    box.innerHTML = `
      <div class="review-done">
        <div class="big">${practice.mode === "cloze" ? `${practice.score}/${total}` : "✓"}</div>
        <h2>خلصت التمرين!</h2>
        <p class="muted">${practice.mode === "cloze" ? "الكلمات اللي غلطت فيها، احفظها من الفيديو عشان تراجعها." : "جرّب كمان مرة بكرة، هتلاقي نفسك فاكر أكتر."}</p>
        <button class="primary" onclick="setPracticeMode(practice.mode)">تاني</button>
        <a href="#/watch/${esc(practice.video.id)}" class="ghost-link">ارجع للفيديو</a>
      </div>`;
    return;
  }
  const head = `<div class="review-top"><span class="muted">${practice.i + 1} / ${practice.items.length}</span>
    <button class="ghost small-btn" id="pr-listen">▶ اسمع <span class="key">P</span></button></div>
    <div id="pr-clip" class="rc-clip"></div>`;
  if (practice.mode === "cloze") {
    box.innerHTML = head + `
      <div class="review-card">
        <div class="rc-sentence big-sentence" dir="ltr">${esc(it.before)}<input id="pr-input" class="blank" autocomplete="off" spellcheck="false" size="${Math.max(4, it.answer.length)}">${esc(it.after)}</div>
        <div class="rc-tr">${renderTranslation(it.translation)}</div>
        <div id="pr-feedback" class="pr-feedback"></div>
      </div>
      <div class="rc-actions"><button class="primary" id="pr-check">اتأكد <span class="key">Enter</span></button>
      <button class="ghost" id="pr-skip">مش عارف</button></div>`;
    $("#pr-input").focus();
    $("#pr-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); practice.answered ? nextPractice() : checkCloze(); } });
    $("#pr-check").onclick = () => (practice.answered ? nextPractice() : checkCloze());
    $("#pr-skip").onclick = () => checkCloze(true);
  } else {
    box.innerHTML = head + `
      <div class="review-card">
        <div class="rc-tr big-tr">${renderTranslation(it.translation)}</div>
        <p class="muted">افتكر الجملة دي بالإنجليزي، أو قولها بصوتك، وبعدين اظهرها.</p>
        <div id="pr-answer" class="rc-sentence big-sentence" dir="ltr" hidden>${esc(it.text)}</div>
      </div>
      <div class="rc-actions"><button class="primary" id="pr-check">اظهر الجملة <span class="key">Enter</span></button></div>`;
    $("#pr-check").onclick = () => (practice.answered ? nextPractice() : revealRecall());
  }
  $("#pr-listen").onclick = playPracticeClip;
}

function playPracticeClip() {
  const it = practice.items[practice.i];
  if (!it) return;
  const box = $("#pr-clip");
  box.classList.add("on");
  playClip(box, practice.video.id, Math.max(0, it.start - 0.2), it.end + 0.2).catch((e) => { box.textContent = e.message; });
}

const normalizeAnswer = (s) => s.toLowerCase().replace(/[’]/g, "'").replace(/[^a-z']/g, "");

function checkCloze(giveUp = false) {
  const it = practice.items[practice.i];
  const input = $("#pr-input");
  const ok = !giveUp && normalizeAnswer(input.value) === normalizeAnswer(it.answer);
  if (ok) practice.score++;
  practice.answered = true;
  input.disabled = true;
  input.classList.add(ok ? "right" : "wrong");
  $("#pr-feedback").innerHTML = ok
    ? `<span class="right-text">صح ✓</span>`
    : `<span class="wrong-text">الإجابة:</span> <b dir="ltr">${esc(it.answer)}</b>`;
  $("#pr-check").innerHTML = `اللي بعده <span class="key">Enter</span>`;
  $("#pr-skip").hidden = true;
  $("#pr-check").focus();
}

function revealRecall() {
  practice.answered = true;
  $("#pr-answer").hidden = false;
  $("#pr-check").innerHTML = `اللي بعده <span class="key">Enter</span>`;
  playPracticeClip();
}

function nextPractice() {
  practice.i++;
  renderPractice();
}

document.addEventListener("keydown", (e) => {
  if ($("#view-practice").hidden || e.ctrlKey || e.metaKey) return;
  if (e.target.matches("input:not(#pr-input), select, textarea")) return;
  if (e.key.toLowerCase() === "p" && !e.target.matches("#pr-input")) { e.preventDefault(); playPracticeClip(); }
  else if (e.key === "Enter" && !e.target.matches("#pr-input, button")) {
    e.preventDefault();
    if (practice.mode === "recall") (practice.answered ? nextPractice() : revealRecall());
    else if (practice.answered) nextPractice();
  }
});

// ---------- stats (home) ----------

async function renderStats() {
  const s = await refreshReviewBadge();
  const box = $("#stats");
  if (!s) { box.hidden = true; return; }
  const max = Math.max(10, ...s.last_30_days.map((d) => d.minutes));
  box.hidden = false;
  box.innerHTML = `
    <div class="stat"><b>${s.streak}</b><span>${s.streak === 1 ? "يوم ورا بعض" : "أيام ورا بعض"}</span></div>
    <div class="stat"><b>${s.today_minutes}</b><span>دقيقة النهارده</span></div>
    <div class="stat"><b>${s.review.total}</b><span>كلمة محفوظة</span></div>
    <a class="stat review-link ${s.review.due_now ? "due" : ""}" href="#/review"><b>${s.review.due_now}</b><span>${s.review.due_now ? "راجعهم دلوقتي ←" : "مفيش مراجعة دلوقتي"}</span></a>
    <div class="bars" title="دقايق المذاكرة في آخر 30 يوم">${s.last_30_days.map((d) =>
      `<i style="height:${Math.max(2, Math.round((d.minutes / max) * 100))}%" title="${d.day}: ${d.minutes} د" class="${d.minutes ? "on" : ""}"></i>`).join("")}</div>`;
}

// time spent watching (only while the video is actually playing)
setInterval(() => {
  if ($("#view-watch").hidden || !state.playerReady || !state.player) return;
  if (state.player.getPlayerState() === PS.PLAYING) api("/api/activity", { method: "POST", body: { seconds: 30 } }).catch(() => {});
}, 30000);

// ---------- start ----------
Promise.all([loadVocab(), loadKnown(), checkStatus()]).then(route);
