"""Paths and user settings (stored as JSON in the data folder)."""
import json
import os
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DSL_DATA_DIR", BASE_DIR / "data"))
AUDIO_DIR = DATA_DIR / "audio"
MEDIA_DIR = DATA_DIR / "media"
DB_PATH = DATA_DIR / "app.db"
SETTINGS_PATH = DATA_DIR / "settings.json"

DEFAULT_SETTINGS = {
    "ollama_url": "http://localhost:11434",
    "model": "",  # empty = first model installed in Ollama
    "source_lang": "en",
    "target_lang": "ar",
    "whisper_model": "small",
    "translation_style": "msa",  # msa = simple Modern Standard Arabic, egyptian = Egyptian colloquial
    "keep_technical": "1",  # keep technical terms / jargon in English inside the translation
    "keep_terms": "",  # extra words the user always wants left in English (comma or new line separated)
    "level": "a2",  # a1..c1: how many common words count as already known
    "karaoke": "1",  # follow the spoken word inside the subtitle
}

LANG_NAMES = {
    "en": "English",
    "ar": "Arabic",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "it": "Italian",
    "tr": "Turkish",
    "ru": "Russian",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
}

_lock = threading.Lock()


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    with _lock:
        if SETTINGS_PATH.exists():
            try:
                settings.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
    return settings


def save_settings(changes: dict) -> dict:
    settings = load_settings()
    for key, value in changes.items():
        if key in DEFAULT_SETTINGS and value is not None:
            settings[key] = str(value).strip()[:4000]
    ensure_dirs()
    with _lock:
        SETTINGS_PATH.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    return settings


def parse_terms(text: str):
    """'API, deploy\nReact' -> ['API', 'deploy', 'React'] (deduplicated, order kept)."""
    seen, out = set(), []
    for raw in (text or "").replace("،", ",").replace("\n", ",").split(","):
        term = raw.strip()
        if term and term.lower() not in seen:
            seen.add(term.lower())
            out.append(term)
    return out
