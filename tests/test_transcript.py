from app.transcript import Segment, clean_text, merge_segments, parse_video_id


def test_parse_video_id():
    vid = "dQw4w9WgXcQ"
    for url in [
        vid,
        f"https://www.youtube.com/watch?v={vid}",
        f"https://www.youtube.com/watch?list=x&v={vid}&t=10s",
        f"https://youtu.be/{vid}?si=abc",
        f"https://www.youtube.com/shorts/{vid}",
        f"https://www.youtube.com/embed/{vid}",
        f"https://m.youtube.com/live/{vid}",
    ]:
        assert parse_video_id(url) == vid, url
    assert parse_video_id("https://example.com") is None
    assert parse_video_id("") is None


def test_clean_text():
    assert clean_text("[Music] hello&#39;s\nworld ♪♪") == "hello's world"
    assert clean_text(">> so what") == "so what"
    assert clean_text("[Applause]") == ""


def test_merge_on_punctuation():
    raw = [
        Segment(0, 2, "when using 6.3 Astra is"),
        Segment(2, 4, "how much more enjoyable"),
        Segment(4, 6, "it is to work with."),
        Segment(6, 8, "Next sentence."),
    ]
    out = merge_segments(raw)
    assert [s.text for s in out] == [
        "when using 6.3 Astra is how much more enjoyable it is to work with.",
        "Next sentence.",
    ]
    assert (out[0].start, out[0].end) == (0, 6)


def test_merge_limits_without_punctuation():
    raw = [Segment(i * 2, i * 2 + 2, f"word{i} more words here") for i in range(20)]
    out = merge_segments(raw, max_duration=10)
    assert len(out) > 1
    assert all(s.end - s.start <= 10 for s in out)
    assert all(len(s.text) <= 140 for s in out)


def test_merge_fixes_overlaps_and_gaps():
    raw = [Segment(0, 5, "Hello there."), Segment(3, 6, "Yes."), Segment(20, 22, "late")]
    out = merge_segments(raw)
    assert out[0].end == 3
    assert len(out) == 3
