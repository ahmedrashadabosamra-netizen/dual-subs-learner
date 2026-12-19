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
            [Segment(i * 3, i * 3 + 3, f"Sentence number {i}.") for i in range(30)],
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
    assert r.json()["title"] == "Test video"

    v = wait_ready(client, VID)
    assert v["status"] == "ready", v["message"]
    assert len(v["segments"]) == 30
    assert all(s["translation"].startswith("ترجمة") for s in v["segments"])
    assert v["transcript_source"] == "youtube"

    assert any(x["id"] == VID for x in client.get("/api/videos").json())

    w = client.post("/api/explain/word", json={"word": "number", "sentence": "Sentence number 1."}).json()
    assert w["meaning"]
    s = client.post("/api/explain/sentence", json={"sentence": "Sentence number 1."}).json()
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
