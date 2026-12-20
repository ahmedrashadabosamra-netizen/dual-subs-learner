from app import srs, words
from app.exercises import cloze_items

NOW = 1_000_000.0


def test_new_card_steps():
    card = {}
    assert srs.schedule(card, 1, NOW)["due"] == NOW + 60
    assert srs.schedule(card, 2, NOW)["due"] == NOW + 600
    good = srs.schedule(card, 3, NOW)
    assert good["due"] == NOW + srs.DAY and good["reps"] == 1
    assert srs.schedule(card, 4, NOW)["due"] == NOW + 4 * srs.DAY


def test_intervals_grow_and_lapse():
    card = srs.schedule({}, 3, NOW)
    card = srs.schedule(card, 3, NOW)
    assert card["interval"] >= 2
    longer = srs.schedule(card, 4, NOW)
    assert longer["interval"] > srs.schedule(card, 3, NOW)["interval"] > srs.schedule(card, 2, NOW)["interval"]
    lapsed = srs.schedule(card, 1, NOW)
    assert lapsed["reps"] == 0 and lapsed["lapses"] == 1 and lapsed["ease"] < card["ease"]


def test_preview_labels():
    p = srs.preview({}, NOW)
    assert p[1] == "1 د" and p[3] == "1 يوم"


def test_forms_and_known():
    assert {"play", "plays"} <= words.forms("plays")
    assert "study" in words.forms("studied")
    assert "run" in words.forms("running")
    known = words.common_words("a2")
    assert words.is_known("people's", known)
    assert not words.is_known("serendipity", known)


def test_difficulty():
    known = {"the", "cat", "sat", "on", "mat"}
    d = words.difficulty(["The cat sat on the mat.", "The cat sat on a xylophone"], known)
    assert d["new_words"] == 2  # "a" and "xylophone"
    assert 0.8 < d["known_ratio"] < 0.9
    assert words.label(0.97) == "سهل عليك"


def test_cloze_prefers_rare_words():
    segs = [{"idx": 0, "start": 0, "end": 2, "text": "We need a reliable deployment pipeline today.", "translation": "x"},
            {"idx": 1, "start": 2, "end": 3, "text": "Hi.", "translation": "y"}]
    items = cloze_items(segs, words.common_words("a2"), seed=1)
    assert len(items) == 1
    assert items[0]["answer"] in ("deployment", "pipeline")
