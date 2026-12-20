import time

import pytest
from fastapi.testclient import TestClient

from app import jobs, transcript
from app.main import app
from app.transcript import Segment

VID = "abcdefghijk"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(transcript, "fetch_title", lambda vid: "Test video")
    monkeypatch.setattr(
        transcript,
        "fetch_youtube_transcript",
        lambda vid, lang: (
            [Segment(i * 3, i * 3 + 3, f"Sentence number {i} about the API.") for i in range(30)],
            "youtube",
        ),
    )
    with TestClient(app) as c:
        yield c


def wait_ready(client, vid, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        v = client.get(f"/api/videos/{vid}").json()
        if v["status"] in ("ready", "error"):
            return v
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_full_flow(client):
    assert client.get("/api/status").json()["ollama_ok"] is True

    r = client.post("/api/videos", json={"url": f"https://youtu.be/{VID}"})
    assert r.status_code == 200
    assert r.json()["videos"][0]["title"] == "Test video"

    v = wait_ready(client, VID)
    assert v["status"] == "ready", v["message"]
    assert len(v["segments"]) == 30
    assert all(s["translation"].startswith("ترجمة") for s in v["segments"])
    assert v["transcript_source"] == "youtube"
    assert "API" in v["glossary"]  # terms that stay in English were collected once

    assert any(x["id"] == VID for x in client.get("/api/videos").json())

    w = client.post("/api/explain/word", json={"word": "number", "sentence": "Sentence number 1 about the API.", "video_id": VID}).json()
    assert w["meaning"]
    s = client.post("/api/explain/sentence", json={"sentence": "Sentence number 1 about the API."}).json()
    assert s["explanation"]

    item = client.post("/api/vocab", json={"word": "number", "meaning": w["meaning"], "video_id": VID, "time": 3}).json()
    assert client.get("/api/vocab").json()[0]["word"] == "number"
    client.delete(f"/api/vocab/{item['id']}")
    assert client.get("/api/vocab").json() == []

    client.delete(f"/api/videos/{VID}")
    assert client.get(f"/api/videos/{VID}").status_code == 404


def test_bad_url(client):
    r = client.post("/api/videos", json={"url": "hello"})
    assert r.status_code == 400


def test_retranslate(client):
    client.post("/api/videos", json={"url": "rrrrrrrrrrr"})
    wait_ready(client, "rrrrrrrrrrr")
    client.put("/api/settings", json={"translation_style": "egyptian"})
    r = client.post("/api/videos/rrrrrrrrrrr/retry?retranslate=true")
    assert r.status_code == 200
    v = wait_ready(client, "rrrrrrrrrrr")
    assert v["status"] == "ready"
    assert all(s["translation"] for s in v["segments"])
    client.put("/api/settings", json={"translation_style": "msa"})


def test_old_database_is_upgraded(tmp_path, monkeypatch):
    import sqlite3

    from app import config, db

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE videos (id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', source_lang TEXT NOT NULL, target_lang TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued', message TEXT NOT NULL DEFAULT '', progress REAL NOT NULL DEFAULT 0, transcript_source TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init()
    db.create_video("x" * 11, "t", "en", "ar")
    assert db.get_video("x" * 11)["glossary"] == ""



def test_error_is_reported(client, monkeypatch):
    def boom(vid, lang):
        raise RuntimeError("no network")

    monkeypatch.setattr(transcript, "fetch_youtube_transcript", boom)
    client.post("/api/videos", json={"url": "zzzzzzzzzzz"})
    v = wait_ready(client, "zzzzzzzzzzz")
    assert v["status"] == "error"
    assert "no network" in v["message"]


def test_settings_roundtrip(client):
    s = client.put("/api/settings", json={"model": "qwen3:8b", "bogus": 1}).json()
    assert s["model"] == "qwen3:8b"
    assert "bogus" not in s
    client.put("/api/settings", json={"model": ""})


def test_many_links_and_errors(client):
    r = client.post("/api/videos", json={"url": "https://youtu.be/mmmmmmmmmm1\nmmmmmmmmmm2 not-a-link"}).json()
    assert [v["id"] for v in r["videos"]] == ["mmmmmmmmmm1", "mmmmmmmmmm2"]
    assert len(r["errors"]) == 1


def test_playlist(client, monkeypatch):
    monkeypatch.setattr(transcript, "expand_playlist", lambda url, limit=50: ["ppppppppp01", "ppppppppp02"])
    r = client.post("/api/videos", json={"url": "https://www.youtube.com/playlist?list=PL123"}).json()
    assert [v["id"] for v in r["videos"]] == ["ppppppppp01", "ppppppppp02"]


def test_review_known_stats_practice(client):
    client.post("/api/videos", json={"url": "qqqqqqqqqqq"})
    v = wait_ready(client, "qqqqqqqqqqq")
    assert "known_ratio" in v and v["level_label"]

    item = client.post("/api/vocab", json={"word": "sentence", "meaning": "جملة", "video_id": "qqqqqqqqqqq", "time": 3, "time_end": 6}).json()
    q = client.get("/api/review").json()
    assert any(c["id"] == item["id"] for c in q["cards"])
    assert set(q["cards"][0]["preview"]) == {"1", "2", "3", "4"}

    after = client.post(f"/api/vocab/{item['id']}/review", json={"grade": 3}).json()
    assert after["reps"] == 1 and after["due"] > time.time() + 3600
    assert all(c["id"] != item["id"] for c in client.get("/api/review").json()["cards"])

    client.post("/api/words/known", json={"word": "Sentence"})
    assert "sentence" in client.get("/api/words").json()["known"]
    client.post("/api/words/known", json={"word": "sentence", "known": False})

    client.post("/api/activity", json={"seconds": 30})
    s = client.get("/api/stats").json()
    assert s["streak"] >= 1 and s["today_reviews"] >= 1 and len(s["last_30_days"]) == 30

    items = client.get("/api/videos/qqqqqqqqqqq/practice").json()
    assert items and all(it["answer"] in it["text"] for it in items)
    assert items[0]["before"] + items[0]["answer"] + items[0]["after"] == items[0]["text"]
    client.delete(f"/api/vocab/{item['id']}")


def test_local_file(client, monkeypatch):
    from app import config

    monkeypatch.setattr(
        transcript, "whisper_transcribe",
        lambda path, lang, size, cb=None: [Segment(0, 2, "Hello from a local file about the API.")],
    )
    r = client.post("/api/local?name=My%20talk.mp4", content=b"fake video bytes")
    assert r.status_code == 200
    v = r.json()
    assert v["kind"] == "local" and v["title"] == "My talk" and v["id"].startswith("local_")
    done = wait_ready(client, v["id"])
    assert done["status"] == "ready", done["message"]
    assert done["transcript_source"] == "whisper"
    m = client.get(f"/media/{v['id']}")
    assert m.status_code == 200 and m.content == b"fake video bytes"
    ranged = client.get(f"/media/{v['id']}", headers={"Range": "bytes=0-3"})
    assert ranged.status_code == 206 and ranged.content == b"fake"
    assert client.post("/api/local?name=notes.txt", content=b"x").status_code == 400
    client.delete(f"/api/videos/{v['id']}")
    assert not list(config.MEDIA_DIR.glob(v["id"] + "*"))


def test_smart_split_for_auto_captions(client, monkeypatch):
    raw = [Segment(i, i + 1, f"word{i} and more") for i in range(30)]
    monkeypatch.setattr(transcript, "fetch_youtube_transcript", lambda vid, lang: (raw, "youtube-auto"))
    client.post("/api/videos", json={"url": "sssssssssss"})
    v = wait_ready(client, "sssssssssss")
    assert v["status"] == "ready"
    # the fake model ends a sentence every 3 fragments
    assert len(v["segments"]) == 10
    assert v["segments"][0]["text"] == "Word0 and more word1 and more word2 and more"


def test_translate_line_for_extension(client):
    r = client.post("/api/translate/line", json={"text": "  We need  to deploy the fix. ", "context": ["Hi."]}).json()
    assert r["translation"] == "ترجمة: We need to deploy the fix."
    again = client.post("/api/translate/line", json={"text": "We need to deploy the fix."}).json()
    assert again == r  # cached
    assert client.post("/api/translate/line", json={"text": "   "}).json() == {"translation": ""}
