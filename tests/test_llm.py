import json

import pytest

from app import llm
from app.config import parse_terms

AR = llm.TranslationOptions(src="en", tgt="ar")


class Recorder:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def chat_json(self, system, user):
        self.calls.append((system, user))
        return self.reply


def test_parse_json_variants():
    assert llm.parse_json('{"a": 1}') == {"a": 1}
    assert llm.parse_json('<think>hmm</think>\n```json\n{"a": 2}\n```') == {"a": 2}
    assert llm.parse_json('Sure! {"a": 3} hope it helps') == {"a": 3}
    with pytest.raises(llm.LLMError):
        llm.parse_json("no json here")


def test_translate_batch_maps_numbers_and_missing():
    client = Recorder({"1": " واحد ", "3": "ثلاثة"})
    out = llm.translate_batch(client, ["one", "two", "three"], AR, before=["zero"], after=["four"])
    assert out == ["واحد", None, "ثلاثة"]
    system, user = client.calls[0]
    assert "Arabic" in system
    payload = json.loads(user)
    assert payload["context_before"] == ["zero"] and payload["context_after"] == ["four"]


def test_translate_batch_unwraps():
    client = Recorder({"translations": {"1": "مرحبا"}})
    assert llm.translate_batch(client, ["hi"], AR) == ["مرحبا"]


def test_bad_translations_are_rejected():
    long = "this is a long english sentence here"
    client = Recorder({"1": "这是中文", "2": long, "3": "API"})
    out = llm.translate_batch(client, ["hello there", long, "API"], AR)
    assert out == [None, None, "API"]  # a short term may legitimately stay as-is


def test_rules_keep_terms_and_style():
    opts = llm.TranslationOptions(style="egyptian", keep_terms=["React", "Astra 6.3"])
    rules = llm.translation_rules(opts)
    assert "Egyptian" in rules
    assert "React, Astra 6.3" in rules
    assert "API, framework" in rules
    plain = llm.translation_rules(llm.TranslationOptions(keep_technical=False))
    assert "Modern Standard Arabic" in plain
    assert "API, framework" not in plain


def test_options_from_settings_merges_terms():
    settings = {"keep_terms": "React, startup\nAPI", "translation_style": "egyptian", "keep_technical": "0"}
    opts = llm.TranslationOptions.from_settings(settings, "en", "ar", glossary=["api", "Docker"])
    assert opts.keep_terms == ["React", "startup", "API", "Docker"]
    assert opts.style == "egyptian" and opts.keep_technical is False
    assert opts.cache_tag() != llm.TranslationOptions().cache_tag()


def test_parse_terms():
    assert parse_terms(" a, b ،c\nA\n\n") == ["a", "b", "c"]


def test_extract_terms_filters_to_transcript():
    client = Recorder({"terms": ["Kubernetes", "Docker", "made up", "Docker", ""]})
    text = "We deploy with Docker and Kubernetes every day."
    assert llm.extract_terms(client, text) == ["Kubernetes", "Docker"]


def test_explain_word_normalises():
    client = Recorder({"meaning": "ممتع", "examples": [{"source": "Fun.", "translation": "ممتع."}, "bad"]})
    out = llm.explain_word(client, "enjoyable", "It is enjoyable.", AR)
    assert out["meaning"] == "ممتع"
    assert out["pos"] == ""
    assert out["examples"] == [{"source": "Fun.", "translation": "ممتع."}]
