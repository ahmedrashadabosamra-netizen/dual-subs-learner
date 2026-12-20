"""SQLite storage: videos, their subtitle segments, saved words and an LLM cache."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import config

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    source_lang TEXT NOT NULL,
    target_lang TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    message TEXT NOT NULL DEFAULT '',
    progress REAL NOT NULL DEFAULT 0,
    transcript_source TEXT NOT NULL DEFAULT '',
    glossary TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS segments (
    video_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL,
    text TEXT NOT NULL,
    translation TEXT,
    PRIMARY KEY (video_id, idx)
);
CREATE TABLE IF NOT EXISTS vocab (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    word TEXT NOT NULL,
    meaning TEXT NOT NULL DEFAULT '',
    pos TEXT NOT NULL DEFAULT '',
    base_form TEXT NOT NULL DEFAULT '',
    sentence TEXT NOT NULL DEFAULT '',
    sentence_translation TEXT NOT NULL DEFAULT '',
    video_id TEXT,
    time REAL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS known_words (
    word TEXT PRIMARY KEY,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    day TEXT PRIMARY KEY,
    seconds REAL NOT NULL DEFAULT 0,
    reviews INTEGER NOT NULL DEFAULT 0,
    saved INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

ACTIVE_STATUSES = ("queued", "transcribing", "translating")

UPGRADES = [
    ("videos", "glossary", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "kind", "TEXT NOT NULL DEFAULT 'youtube'"),
    ("videos", "media_path", "TEXT NOT NULL DEFAULT ''"),
    ("vocab", "time_end", "REAL"),
    ("vocab", "ease", "REAL NOT NULL DEFAULT 2.5"),
    ("vocab", "interval", "REAL NOT NULL DEFAULT 0"),
    ("vocab", "reps", "INTEGER NOT NULL DEFAULT 0"),
    ("vocab", "lapses", "INTEGER NOT NULL DEFAULT 0"),
    ("vocab", "due", "REAL"),
    ("vocab", "last_review", "REAL"),
]


@contextmanager
def connect():
    with _lock:
        conn = sqlite3.connect(config.DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init() -> None:
    config.ensure_dirs()
    with connect() as conn:
        conn.executescript(SCHEMA)
        # upgrade databases made by older versions
        for table, column, ddl in UPGRADES:
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        conn.execute("UPDATE vocab SET due = created_at WHERE due IS NULL")


# ---------- videos ----------

def get_video(video_id: str):
    with connect() as conn:
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        return dict(row) if row else None


def list_videos():
    with connect() as conn:
        rows = conn.execute(
            """SELECT v.*,
                      (SELECT COUNT(*) FROM segments s WHERE s.video_id = v.id) AS segment_count
               FROM videos v ORDER BY created_at DESC"""
        ).fetchall()
        return [dict(r) for r in rows]


def create_video(video_id: str, title: str, source_lang: str, target_lang: str,
                 kind: str = "youtube", media_path: str = "") -> None:
    with connect() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO videos (id, title, source_lang, target_lang, kind, media_path, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (video_id, title, source_lang, target_lang, kind, media_path, time.time()),
        )


def update_video(video_id: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE videos SET {cols} WHERE id = ?", (*fields.values(), video_id))


def delete_video(video_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM segments WHERE video_id = ?", (video_id,))
        conn.execute("DELETE FROM videos WHERE id = ?", (video_id,))


def active_video_ids():
    with connect() as conn:
        marks = ",".join("?" for _ in ACTIVE_STATUSES)
        rows = conn.execute(f"SELECT id FROM videos WHERE status IN ({marks})", ACTIVE_STATUSES)
        return [r["id"] for r in rows]


# ---------- segments ----------

def save_segments(video_id: str, segments) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM segments WHERE video_id = ?", (video_id,))
        conn.executemany(
            "INSERT INTO segments (video_id, idx, start, end, text) VALUES (?, ?, ?, ?, ?)",
            [(video_id, i, s.start, s.end, s.text) for i, s in enumerate(segments)],
        )


def get_segments(video_id: str):
    with connect() as conn:
        rows = conn.execute(
            "SELECT idx, start, end, text, translation FROM segments WHERE video_id = ? ORDER BY idx",
            (video_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def set_translations(video_id: str, pairs) -> None:
    """pairs: iterable of (idx, translation)."""
    with connect() as conn:
        conn.executemany(
            "UPDATE segments SET translation = ? WHERE video_id = ? AND idx = ?",
            [(t, video_id, i) for i, t in pairs],
        )


def clear_translations(video_id: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE segments SET translation = NULL WHERE video_id = ?", (video_id,))


# ---------- vocab ----------

VOCAB_FIELDS = ("word", "meaning", "pos", "base_form", "sentence", "sentence_translation", "video_id", "time", "time_end")


def add_vocab(item: dict) -> dict:
    values = {k: item.get(k) for k in VOCAB_FIELDS}
    for k in VOCAB_FIELDS[:6]:
        values[k] = (values[k] or "").strip()
    with connect() as conn:
        cur = conn.execute(
            f"INSERT INTO vocab ({', '.join(VOCAB_FIELDS)}, created_at, due) VALUES ({', '.join('?' * (len(VOCAB_FIELDS) + 2))})",
            (*values.values(), time.time(), time.time()),
        )
        row = conn.execute("SELECT * FROM vocab WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def list_vocab():
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM vocab ORDER BY created_at DESC")]


def delete_vocab(vocab_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM vocab WHERE id = ?", (vocab_id,))


def get_vocab(vocab_id: int):
    with connect() as conn:
        row = conn.execute("SELECT * FROM vocab WHERE id = ?", (vocab_id,)).fetchone()
        return dict(row) if row else None


def due_vocab(now: float, limit: int = 100):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM vocab WHERE due <= ? ORDER BY reps > 0 DESC, due LIMIT ?", (now, limit)
        ).fetchall()
        return [dict(r) for r in rows]


def review_counts(now: float, day_end: float) -> dict:
    with connect() as conn:
        row = conn.execute(
            """SELECT COUNT(*) AS total,
                      SUM(due <= ?) AS due_now,
                      SUM(due <= ?) AS due_today,
                      SUM(reps = 0 AND last_review IS NULL) AS new,
                      SUM(interval >= 21) AS mature
               FROM vocab""",
            (now, day_end),
        ).fetchone()
        return {k: int(row[k] or 0) for k in row.keys()}


def update_schedule(vocab_id: int, fields: dict) -> None:
    update_table("vocab", vocab_id, fields)


def update_table(table: str, row_id, fields: dict) -> None:
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE {table} SET {cols} WHERE id = ?", (*fields.values(), row_id))


# ---------- known words ----------

def known_words():
    with connect() as conn:
        return {r["word"] for r in conn.execute("SELECT word FROM known_words")}


def set_known(word: str, known: bool) -> None:
    with connect() as conn:
        if known:
            conn.execute("INSERT OR IGNORE INTO known_words (word, created_at) VALUES (?, ?)", (word.lower(), time.time()))
        else:
            conn.execute("DELETE FROM known_words WHERE word = ?", (word.lower(),))


# ---------- activity (for stats & streak) ----------

def add_activity(day: str, seconds: float = 0, reviews: int = 0, saved: int = 0) -> None:
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO activity (day) VALUES (?)", (day,))
        conn.execute(
            "UPDATE activity SET seconds = seconds + ?, reviews = reviews + ?, saved = saved + ? WHERE day = ?",
            (seconds, reviews, saved, day),
        )


def activity_days():
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM activity ORDER BY day DESC LIMIT 400")]


# ---------- cache ----------

def cache_get(key: str):
    with connect() as conn:
        row = conn.execute("SELECT value FROM cache WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else None


def cache_set(key: str, value) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO cache (key, value) VALUES (?, ?)",
            (key, json.dumps(value, ensure_ascii=False)),
        )
