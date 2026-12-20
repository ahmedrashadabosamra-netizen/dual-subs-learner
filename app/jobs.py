"""Background processing of a video: get the text, then translate it batch by batch."""
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from . import config, db, llm, transcript

log = logging.getLogger("dual-subs")

BATCH_SIZE = 12
CONTEXT_LINES = 3
CONTEXT_AFTER = 2

# One video at a time: the local model is the bottleneck anyway.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video-job")
_pending = set()
_pending_lock = threading.Lock()


def start(video_id: str) -> None:
    with _pending_lock:
        if video_id in _pending:
            return
        _pending.add(video_id)
    db.update_video(video_id, status="queued", message="في الانتظار…", progress=0)
    _executor.submit(_run_safely, video_id)


def _run_safely(video_id: str) -> None:
    try:
        process(video_id)
    except Exception as exc:  # noqa: BLE001 - shown to the user
        log.exception("Processing %s failed", video_id)
        db.update_video(video_id, status="error", message=str(exc) or type(exc).__name__)
    finally:
        with _pending_lock:
            _pending.discard(video_id)


def process(video_id: str) -> None:
    video = db.get_video(video_id)
    if video is None:
        return
    settings = config.load_settings()
    src, tgt = video["source_lang"], video["target_lang"]

    if not db.get_segments(video_id):
        _transcribe(video_id, src, settings)

    client = llm.get_client(settings)
    segments = db.get_segments(video_id)
    todo = [s for s in segments if not s["translation"]]
    total = len(segments)
    done = total - len(todo)

    if todo:
        glossary = _glossary(video_id, client, segments, src, settings)
        opts = llm.TranslationOptions.from_settings(settings, src, tgt, glossary, video["title"])
        db.update_video(video_id, status="translating", message="جاري الترجمة…", progress=done / max(total, 1))

    for start_at in range(0, len(todo), BATCH_SIZE):
        batch = todo[start_at : start_at + BATCH_SIZE]
        first, last = batch[0]["idx"], batch[-1]["idx"]
        before = [s["text"] for s in segments[max(0, first - CONTEXT_LINES) : first]]
        after = [s["text"] for s in segments[last + 1 : last + 1 + CONTEXT_AFTER]]
        lines = [s["text"] for s in batch]
        results = llm.translate_batch(client, lines, opts, before, after)
        # Anything the model skipped or garbled gets a second, single-line attempt.
        for i, value in enumerate(results):
            if value is None:
                retry = llm.translate_one(client, lines[i], opts, before + lines[:i], lines[i + 1 :] + after)
                results[i] = retry or "—"
        db.set_translations(video_id, [(s["idx"], t) for s, t in zip(batch, results)])
        done += len(batch)
        model_name = getattr(client, "model", "") or ""
        db.update_video(
            video_id,
            progress=done / max(total, 1),
            message=f"جاري الترجمة… {done}/{total}" + (f" ({model_name})" if model_name else ""),
        )

    db.update_video(video_id, status="ready", message="", progress=1)


def _transcribe(video_id: str, src: str, settings: dict) -> None:
    video = db.get_video(video_id)
    db.update_video(video_id, status="transcribing", message="جاري جلب الترجمة من يوتيوب…", progress=0)
    try:
        if video["kind"] == "local":
            raise transcript.TranscriptUnavailable("local file")
        raw, source = transcript.fetch_youtube_transcript(video_id, src)
    except transcript.TranscriptUnavailable as exc:
        log.info("No YouTube captions for %s (%s); using Whisper", video_id, exc)
        if video["kind"] == "local":
            audio = video["media_path"]
        else:
            db.update_video(video_id, message="مفيش ترجمة على يوتيوب. جاري تحميل الصوت…")
            audio = transcript.download_audio(video_id)
        db.update_video(video_id, message="جاري تحويل الكلام لنص بـ Whisper… (أول مرة بتاخد وقت)")

        def on_progress(fraction):
            db.update_video(
                video_id,
                progress=fraction,
                message=f"جاري تحويل الكلام لنص بـ Whisper… {int(fraction * 100)}%",
            )

        raw = transcript.whisper_transcribe(audio, src, settings["whisper_model"], on_progress)
        source = "whisper"

    segments = None
    if source == "youtube-auto" and transcript.needs_smart_split(raw):
        segments = _smart_split(video_id, raw, settings)
    if not segments:
        segments = transcript.merge_segments(raw)
    if not segments:
        raise RuntimeError("ملقيناش أي كلام في الفيديو ده.")
    db.save_segments(video_id, segments)
    db.update_video(video_id, transcript_source=source)


SPLIT_BATCH = 80


def _smart_split(video_id: str, raw, settings: dict):
    """Auto captions have no punctuation; let the model find where sentences end."""
    client = llm.get_client(settings)
    ends = set()
    try:
        for start in range(0, len(raw), SPLIT_BATCH):
            db.update_video(
                video_id,
                message="بنقسّم الكلام لجمل مفهومة…",
                progress=start / max(len(raw), 1),
            )
            chunk = [transcript.clean_text(s.text) for s in raw[start : start + SPLIT_BATCH]]
            ends |= llm.find_sentence_ends(client, chunk, start)
    except llm.LLMError as exc:
        log.warning("Smart split failed for %s: %s", video_id, exc)
        return None
    if len(ends) < len(raw) / 40:  # the model gave (almost) nothing useful
        return None
    return transcript.merge_by_ends(raw, ends)


def _glossary(video_id: str, client, segments, src: str, settings: dict):
    """Terms of this video that stay in English (names, jargon), found once and reused for every batch."""
    video = db.get_video(video_id)
    if video.get("glossary"):
        try:
            return json.loads(video["glossary"])
        except ValueError:
            pass
    if str(settings.get("keep_technical", "1")) in ("0", "", "false"):
        return []
    db.update_video(video_id, status="translating", message="بنجهّز قائمة المصطلحات اللي هتفضل بالإنجليزي…")
    try:
        terms = llm.extract_terms(client, " ".join(s["text"] for s in segments), src)
    except llm.LLMError as exc:
        log.warning("Could not extract terms for %s: %s", video_id, exc)
        terms = []
    db.update_video(video_id, glossary=json.dumps(terms, ensure_ascii=False))
    return terms


def resume_unfinished() -> None:
    for video_id in db.active_video_ids():
        start(video_id)
