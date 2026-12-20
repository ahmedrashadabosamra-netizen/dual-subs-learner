"""Getting the spoken text of a video as timed segments.

1. YouTube captions (manual first, then auto-generated) - fast, no AI needed.
2. Fallback: download the audio with yt-dlp and transcribe it locally with Whisper.
"""
import html
import re
import threading
from dataclasses import dataclass

from . import config


@dataclass
class Segment:
    start: float
    end: float
    text: str


class TranscriptUnavailable(Exception):
    """YouTube has no captions we can use for this video."""


_ID_RE = re.compile(r"(?:v=|/shorts/|youtu\.be/|/embed/|/live/|/v/)([A-Za-z0-9_-]{11})")
_BARE_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")


def parse_video_id(url_or_id: str):
    text = (url_or_id or "").strip()
    if _BARE_ID_RE.fullmatch(text):
        return text
    match = _ID_RE.search(text)
    return match.group(1) if match else None


# ---------- cleaning & merging ----------

_NOISE_RE = re.compile(r"\[[^\]]*\]|\([^)]*(?:music|applause|laughter)[^)]*\)|♪+", re.I)
_SENTENCE_END_RE = re.compile(r"[.!?…][\"'”’)\]]*$")


def clean_text(text: str) -> str:
    text = html.unescape(text or "")
    text = _NOISE_RE.sub(" ", text)
    text = text.replace(">>", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", text).strip()


def merge_segments(raw, max_chars: int = 140, max_duration: float = 10.0, max_gap: float = 1.5):
    """Join small caption fragments into readable sentence-sized segments."""
    merged = []
    current = None
    for seg in raw:
        text = clean_text(seg.text)
        if not text:
            continue
        if current is None:
            current = Segment(seg.start, seg.end, text)
            continue
        must_break = (
            _SENTENCE_END_RE.search(current.text)
            or seg.start - current.end > max_gap
            or len(current.text) + 1 + len(text) > max_chars
            or seg.end - current.start > max_duration
        )
        if must_break:
            merged.append(current)
            current = Segment(seg.start, seg.end, text)
        else:
            current.text += " " + text
            current.end = max(current.end, seg.end)
    if current is not None:
        merged.append(current)

    # YouTube fragments overlap; make every segment end where the next one starts.
    for a, b in zip(merged, merged[1:]):
        if b.start > a.start and a.end > b.start:
            a.end = b.start
    return merged


def merge_by_ends(raw, ends, max_duration: float = 15.0):
    """Join fragments into sentences using the fragment numbers that end a sentence (from the AI)."""
    ends = set(ends)
    merged, current = [], None
    for i, seg in enumerate(raw):
        text = clean_text(seg.text)
        if text:
            if current is None:
                current = Segment(seg.start, seg.end, text)
            elif seg.end - current.start > max_duration:
                merged.append(current)
                current = Segment(seg.start, seg.end, text)
            else:
                current.text += " " + text
                current.end = max(current.end, seg.end)
        if current is not None and i in ends:
            merged.append(current)
            current = None
    if current is not None:
        merged.append(current)
    for seg in merged:  # captions without punctuation: make them look like sentences
        if seg.text and seg.text[0].islower():
            seg.text = seg.text[0].upper() + seg.text[1:]
    for a, b in zip(merged, merged[1:]):
        if b.start > a.start and a.end > b.start:
            a.end = b.start
    return merged


def needs_smart_split(raw) -> bool:
    """Auto-generated captions usually have (almost) no punctuation."""
    texts = [clean_text(s.text) for s in raw]
    texts = [t for t in texts if t]
    if len(texts) < 8:
        return False
    punctuated = sum(1 for t in texts if _SENTENCE_END_RE.search(t))
    return punctuated / len(texts) < 0.15


# ---------- source 1: YouTube captions ----------

def fetch_youtube_transcript(video_id: str, lang: str):
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api import CouldNotRetrieveTranscript

    try:
        transcripts = list(YouTubeTranscriptApi().list(video_id))
    except CouldNotRetrieveTranscript as exc:
        raise TranscriptUnavailable(str(exc).splitlines()[0] if str(exc) else type(exc).__name__) from exc

    def matches(t):
        return t.language_code.split("-")[0].lower() == lang.lower()

    candidates = [t for t in transcripts if matches(t) and not t.is_generated]
    candidates += [t for t in transcripts if matches(t) and t.is_generated]
    if not candidates:
        raise TranscriptUnavailable(f"No '{lang}' captions on YouTube")

    chosen = candidates[0]
    try:
        fetched = chosen.fetch()
    except CouldNotRetrieveTranscript as exc:
        raise TranscriptUnavailable(type(exc).__name__) from exc
    segments = [Segment(s.start, s.start + s.duration, s.text) for s in fetched]
    if not segments:
        raise TranscriptUnavailable("Captions are empty")
    return segments, ("youtube-auto" if chosen.is_generated else "youtube")


# ---------- source 2: Whisper on this computer ----------

_whisper_models = {}
_whisper_lock = threading.Lock()


def _get_whisper(model_size: str):
    from faster_whisper import WhisperModel

    with _whisper_lock:
        if model_size not in _whisper_models:
            _whisper_models[model_size] = WhisperModel(model_size, device="auto", compute_type="int8")
        return _whisper_models[model_size]


def download_audio(video_id: str) -> str:
    import yt_dlp

    for existing in config.AUDIO_DIR.glob(f"{video_id}.*"):
        if existing.suffix not in (".part", ".ytdl"):
            return str(existing)
    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(config.AUDIO_DIR / f"{video_id}.%(ext)s"),
        "quiet": True,
        "noprogress": True,
        "noplaylist": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
        return ydl.prepare_filename(info)


def whisper_transcribe(audio_path: str, lang: str, model_size: str, on_progress=None):
    model = _get_whisper(model_size)
    pieces, info = model.transcribe(audio_path, language=lang, vad_filter=True)
    duration = info.duration or 0
    segments = []
    for piece in pieces:
        segments.append(Segment(piece.start, piece.end, piece.text))
        if on_progress and duration:
            on_progress(min(piece.end / duration, 1.0))
    return segments


def is_playlist_url(url: str) -> bool:
    return "list=" in url and ("/playlist" in url or parse_video_id(url) is None)


def expand_playlist(url: str, limit: int = 50):
    """Video ids of a YouTube playlist (no download)."""
    import yt_dlp

    opts = {"extract_flat": True, "quiet": True, "playlistend": limit, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    ids = []
    for entry in info.get("entries") or []:
        vid = entry.get("id") if isinstance(entry, dict) else None
        if vid and _BARE_ID_RE.fullmatch(vid):
            ids.append(vid)
    return ids[:limit]


def fetch_title(video_id: str) -> str:
    """Video title via YouTube oEmbed (no API key). Empty string on failure."""
    import httpx

    try:
        resp = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            timeout=10,
        )
        if resp.status_code == 200:
            return resp.json().get("title", "")
    except (httpx.HTTPError, ValueError):
        pass
    return ""
