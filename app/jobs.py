"""Background processing of a video: get the text, then translate it batch by batch."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from . import config, db, llm, transcript

log = logging.getLogger("dual-subs")

BATCH_SIZE = 12
CONTEXT_LINES = 3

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
    model_name = getattr(client, "model", "") or ""
    db.update_video(video_id, status="translating", message="جاري الترجمة…", progress=done / max(total, 1))

    for start_at in range(0, len(todo), BATCH_SIZE):
        batch = todo[start_at : start_at + BATCH_SIZE]
        first = batch[0]["idx"]
        context = [s["text"] for s in segments[max(0, first - CONTEXT_LINES) : first]]
        lines = [s["text"] for s in batch]
        results = llm.translate_batch(client, lines, context, src, tgt)
        # Anything the model skipped gets a second, single-line attempt.
        for i, value in enumerate(results):
            if value is None:
                results[i] = llm.translate_one(client, lines[i], context + lines[:i], src, tgt) or "—"
        db.set_translations(video_id, [(s["idx"], t) for s, t in zip(batch, results)])
        done += len(batch)
        model_name = getattr(client, "model", "") or model_name
        db.update_video(
            video_id,
            progress=done / max(total, 1),
            message=f"جاري الترجمة… {done}/{total}" + (f" ({model_name})" if model_name else ""),
        )

    db.update_video(video_id, status="ready", message="", progress=1)


def _transcribe(video_id: str, src: str, settings: dict) -> None:
    db.update_video(video_id, status="transcribing", message="جاري جلب الترجمة من يوتيوب…", progress=0)
    try:
        raw, source = transcript.fetch_youtube_transcript(video_id, src)
    except transcript.TranscriptUnavailable as exc:
        log.info("No YouTube captions for %s (%s); using Whisper", video_id, exc)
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

    segments = transcript.merge_segments(raw)
    if not segments:
        raise RuntimeError("ملقيناش أي كلام في الفيديو ده.")
    db.save_segments(video_id, segments)
    db.update_video(video_id, transcript_source=source)


def resume_unfinished() -> None:
    for video_id in db.active_video_ids():
        start(video_id)
