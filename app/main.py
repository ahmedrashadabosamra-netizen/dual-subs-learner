"""HTTP API + the web page."""
import hashlib
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db, jobs, llm, transcript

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
    url: str


@app.get("/api/videos")
def list_videos():
    return db.list_videos()


@app.post("/api/videos")
def add_video(body: VideoIn):
    video_id = transcript.parse_video_id(body.url)
    if not video_id:
        raise HTTPException(status_code=400, detail="الرابط ده مش رابط فيديو يوتيوب.")
    existing = db.get_video(video_id)
    if existing is None:
        settings = config.load_settings()
        title = transcript.fetch_title(video_id)
        db.create_video(video_id, title, settings["source_lang"], settings["target_lang"])
        jobs.start(video_id)
    elif existing["status"] == "error":
        jobs.start(video_id)
    return db.get_video(video_id)


@app.get("/api/videos/{video_id}")
def get_video(video_id: str):
    video = db.get_video(video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="الفيديو مش موجود.")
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


# ---------- vocabulary ----------

class VocabIn(BaseModel):
    word: str
    meaning: str = ""
    pos: str = ""
    base_form: str = ""
    sentence: str = ""
    sentence_translation: str = ""
    video_id: str | None = None
    time: float | None = None


@app.get("/api/vocab")
def list_vocab():
    return db.list_vocab()


@app.post("/api/vocab")
def add_vocab(body: VocabIn):
    if not body.word.strip():
        raise HTTPException(status_code=400, detail="الكلمة فاضية.")
    return db.add_vocab(body.model_dump())


@app.delete("/api/vocab/{vocab_id}")
def delete_vocab(vocab_id: int):
    db.delete_vocab(vocab_id)
    return {"ok": True}
