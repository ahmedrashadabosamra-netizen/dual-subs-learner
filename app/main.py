"""HTTP API + the web page."""
import hashlib
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db, exercises, jobs, llm, srs, transcript, words

STATIC_DIR = config.BASE_DIR / "app" / "static"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(_app):
    db.init()
    jobs.resume_unfinished()
    yield


app = FastAPI(title="Dual Subs Learner", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


def _llm_error(exc: llm.LLMError):
    raise HTTPException(status_code=503, detail=str(exc))


# ---------- status & settings ----------

@app.get("/api/status")
def status():
    settings = config.load_settings()
    client = llm.get_client(settings)
    try:
        models = client.list_models()
        return {"ollama_ok": True, "models": models, "settings": settings, "error": ""}
    except llm.LLMError as exc:
        return {"ollama_ok": False, "models": [], "settings": settings, "error": str(exc)}


class SettingsIn(BaseModel):
    level: str | None = None
    karaoke: str | None = None
    translation_style: str | None = None
    keep_technical: str | None = None
    keep_terms: str | None = None
    ollama_url: str | None = None
    model: str | None = None
    source_lang: str | None = None
    target_lang: str | None = None
    whisper_model: str | None = None


@app.put("/api/settings")
def update_settings(body: SettingsIn):
    return config.save_settings(body.model_dump(exclude_none=True))


# ---------- videos ----------

class VideoIn(BaseModel):
    url: str  # one or more links (one per line) or a playlist link


def _known_set():
    settings = config.load_settings()
    return words.common_words(settings.get("level", "a2")) | db.known_words()


def _with_difficulty(video: dict, known=None) -> dict:
    segs = db.get_segments(video["id"])
    if segs:
        d = words.difficulty((s["text"] for s in segs), known if known is not None else _known_set())
        video.update(d, level_label=words.label(d["known_ratio"]))
    return video


@app.get("/api/videos")
def list_videos():
    known = _known_set()
    return [_with_difficulty(v, known) for v in db.list_videos()]


def _add_one(video_id: str, settings: dict) -> dict:
    existing = db.get_video(video_id)
    if existing is None:
        title = transcript.fetch_title(video_id)
        db.create_video(video_id, title, settings["source_lang"], settings["target_lang"])
        jobs.start(video_id)
    elif existing["status"] == "error":
        jobs.start(video_id)
    return db.get_video(video_id)


@app.post("/api/videos")
def add_video(body: VideoIn):
    settings = config.load_settings()
    ids, errors = [], []
    for part in body.url.split():
        if transcript.is_playlist_url(part):
            try:
                found = transcript.expand_playlist(part)
            except Exception as exc:  # noqa: BLE001 - shown to the user
                errors.append(f"مقدرناش نقرا الـ playlist: {exc}")
                continue
            if not found:
                errors.append("الـ playlist فاضية أو خاصة.")
            ids += found
        else:
            vid = transcript.parse_video_id(part)
            if vid:
                ids.append(vid)
            else:
                errors.append(f"ده مش رابط يوتيوب: {part[:80]}")
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise HTTPException(status_code=400, detail=errors[0] if errors else "الرابط ده مش رابط فيديو يوتيوب.")
    return {"videos": [_add_one(v, settings) for v in ids], "errors": errors}


MEDIA_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".mp3", ".m4a", ".wav", ".ogg", ".opus", ".flac", ".aac"}


@app.post("/api/local")
async def add_local(request: Request, name: str):
    ext = Path(name).suffix.lower()
    if ext not in MEDIA_EXTS:
        raise HTTPException(status_code=400, detail="نوع الملف ده مش مدعوم. جرّب mp4 أو mkv أو mp3.")
    config.ensure_dirs()
    tmp = config.MEDIA_DIR / f"upload-{uuid.uuid4().hex}{ext}"
    digest = hashlib.sha256()
    with tmp.open("wb") as fh:
        async for chunk in request.stream():
            digest.update(chunk)
            fh.write(chunk)
    video_id = "local_" + digest.hexdigest()[:12]
    target = config.MEDIA_DIR / f"{video_id}{ext}"
    if target.exists():
        tmp.unlink()
    else:
        tmp.replace(target)
    settings = config.load_settings()
    if db.get_video(video_id) is None:
        db.create_video(video_id, Path(name).stem, settings["source_lang"], settings["target_lang"],
                        kind="local", media_path=str(target))
        jobs.start(video_id)
    return db.get_video(video_id)


@app.get("/media/{video_id}")
def media(video_id: str):
    video = db.get_video(video_id)
    if not video or video["kind"] != "local" or not Path(video["media_path"]).exists():
        raise HTTPException(status_code=404, detail="الملف مش موجود.")
    return FileResponse(video["media_path"])


@app.get("/api/videos/{video_id}/practice")
def practice(video_id: str, count: int = 15):
    if db.get_video(video_id) is None:
        raise HTTPException(status_code=404, detail="الفيديو مش موجود.")
    return exercises.cloze_items(db.get_segments(video_id), _known_set(), count)


@app.get("/api/videos/{video_id}")
def get_video(video_id: str):
    video = db.get_video(video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="الفيديو مش موجود.")
    _with_difficulty(video)
    video["segments"] = db.get_segments(video_id)
    return video


@app.post("/api/videos/{video_id}/retry")
def retry_video(video_id: str, retranslate: bool = False):
    if db.get_video(video_id) is None:
        raise HTTPException(status_code=404, detail="الفيديو مش موجود.")
    if retranslate:
        db.clear_translations(video_id)
        db.update_video(video_id, glossary="")
    jobs.start(video_id)
    return db.get_video(video_id)


@app.delete("/api/videos/{video_id}")
def delete_video(video_id: str):
    video = db.get_video(video_id)
    if video and video["kind"] == "local" and video["media_path"]:
        Path(video["media_path"]).unlink(missing_ok=True)
    db.delete_video(video_id)
    return {"ok": True}


# ---------- explanations ----------

class WordIn(BaseModel):
    word: str
    sentence: str
    video_id: str | None = None


class SentenceIn(BaseModel):
    sentence: str
    video_id: str | None = None


def _cache_key(*parts) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _opts(video_id):
    settings = config.load_settings()
    video = db.get_video(video_id) if video_id else None
    glossary = []
    if video and video.get("glossary"):
        try:
            glossary = json.loads(video["glossary"])
        except ValueError:
            pass
    src = video["source_lang"] if video else None
    tgt = video["target_lang"] if video else None
    return settings, llm.TranslationOptions.from_settings(settings, src, tgt, glossary)


@app.post("/api/explain/word")
def explain_word(body: WordIn):
    settings, opts = _opts(body.video_id)
    client = llm.get_client(settings)
    key = _cache_key("word", opts.src, opts.tgt, opts.cache_tag(), body.word.lower(), body.sentence)
    cached = db.cache_get(key)
    if cached:
        return cached
    try:
        result = llm.explain_word(client, body.word, body.sentence, opts)
    except llm.LLMError as exc:
        _llm_error(exc)
    db.cache_set(key, result)
    return result


@app.post("/api/explain/sentence")
def explain_sentence(body: SentenceIn):
    settings, opts = _opts(body.video_id)
    client = llm.get_client(settings)
    key = _cache_key("sentence", opts.src, opts.tgt, opts.cache_tag(), body.sentence)
    cached = db.cache_get(key)
    if cached:
        return cached
    try:
        result = llm.explain_sentence(client, body.sentence, opts)
    except llm.LLMError as exc:
        _llm_error(exc)
    db.cache_set(key, result)
    return result


# ---------- live translation (browser extension) ----------

class LineIn(BaseModel):
    text: str
    context: list[str] = []


@app.post("/api/translate/line")
def translate_line(body: LineIn):
    """One subtitle line seen on another site (Netflix, Prime…), translated on the spot."""
    text = " ".join(body.text.split())[:500]
    if not text:
        return {"translation": ""}
    settings, opts = _opts(None)
    key = _cache_key("line", opts.src, opts.tgt, opts.cache_tag(), text)
    cached = db.cache_get(key)
    if cached:
        return cached
    client = llm.get_client(settings)
    context = [" ".join(c.split())[:300] for c in body.context[-3:]]
    try:
        translation = llm.translate_one(client, text, opts, context)
    except llm.LLMError as exc:
        _llm_error(exc)
    result = {"translation": translation or ""}
    if translation:
        db.cache_set(key, result)
    return result


# ---------- vocabulary ----------

# ---------- review (spaced repetition) ----------

class ReviewIn(BaseModel):
    grade: int


def _day_end(now: float) -> float:
    d = datetime.fromtimestamp(now)
    return datetime(d.year, d.month, d.day).timestamp() + 86400


@app.get("/api/review")
def review_queue(limit: int = 100):
    now = time.time()
    cards = db.due_vocab(now, limit)
    for c in cards:
        c["preview"] = srs.preview(c, now)
    return {"cards": cards, "counts": db.review_counts(now, _day_end(now))}


@app.post("/api/vocab/{vocab_id}/review")
def review_card(vocab_id: int, body: ReviewIn):
    card = db.get_vocab(vocab_id)
    if card is None:
        raise HTTPException(status_code=404, detail="الكلمة مش موجودة.")
    now = time.time()
    db.update_schedule(vocab_id, srs.schedule(card, body.grade, now))
    db.add_activity(_today(), reviews=1)
    return db.get_vocab(vocab_id)


# ---------- known words & level ----------

class KnownIn(BaseModel):
    word: str
    known: bool = True


@app.get("/api/words")
def known_words():
    settings = config.load_settings()
    return {"common": sorted(words.common_words(settings.get("level", "a2"))), "known": sorted(db.known_words())}


@app.post("/api/words/known")
def set_known(body: KnownIn):
    if not body.word.strip():
        raise HTTPException(status_code=400, detail="الكلمة فاضية.")
    db.set_known(body.word.strip(), body.known)
    return {"ok": True}


# ---------- stats ----------

class ActivityIn(BaseModel):
    seconds: float


def _today() -> str:
    return date.today().isoformat()


@app.post("/api/activity")
def add_activity(body: ActivityIn):
    db.add_activity(_today(), seconds=max(0.0, min(body.seconds, 600.0)))
    return {"ok": True}


@app.get("/api/stats")
def stats():
    days = {d["day"]: d for d in db.activity_days()}
    streak, day = 0, date.today()
    if day.isoformat() not in days:  # today not started yet: the streak can still continue
        day -= timedelta(days=1)
    while day.isoformat() in days:
        streak += 1
        day -= timedelta(days=1)
    today = days.get(_today(), {"seconds": 0, "reviews": 0, "saved": 0})
    last = []
    for i in range(29, -1, -1):
        d = (date.today() - timedelta(days=i)).isoformat()
        last.append({"day": d, "minutes": round(days.get(d, {}).get("seconds", 0) / 60, 1)})
    now = time.time()
    return {
        "streak": streak,
        "today_minutes": round(today["seconds"] / 60),
        "today_reviews": today["reviews"],
        "total_minutes": round(sum(d["seconds"] for d in days.values()) / 60),
        "known_words": len(db.known_words()),
        "review": db.review_counts(now, _day_end(now)),
        "last_30_days": last,
    }


class VocabIn(BaseModel):
    word: str
    meaning: str = ""
    pos: str = ""
    base_form: str = ""
    sentence: str = ""
    sentence_translation: str = ""
    video_id: str | None = None
    time: float | None = None
    time_end: float | None = None


@app.get("/api/vocab")
def list_vocab():
    return db.list_vocab()


@app.post("/api/vocab")
def add_vocab(body: VocabIn):
    if not body.word.strip():
        raise HTTPException(status_code=400, detail="الكلمة فاضية.")
    item = db.add_vocab(body.model_dump())
    db.add_activity(_today(), saved=1)
    return item


@app.delete("/api/vocab/{vocab_id}")
def delete_vocab(vocab_id: int):
    db.delete_vocab(vocab_id)
    return {"ok": True}
