import pytest

from app import llm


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
    out = llm.translate_batch(client, ["one", "two", "three"], [], "en", "ar")
    assert out == ["واحد", None, "ثلاثة"]
    assert "Arabic" in client.calls[0][0]


def test_translate_batch_unwraps():
    client = Recorder({"translations": {"1": "مرحبا"}})
    assert llm.translate_batch(client, ["hi"], [], "en", "ar") == ["مرحبا"]


def test_explain_word_normalises():
    client = Recorder({"meaning": "ممتع", "examples": [{"source": "Fun.", "translation": "ممتع."}, "bad"]})
    out = llm.explain_word(client, "enjoyable", "It is enjoyable.", "en", "ar")
    assert out["meaning"] == "ممتع"
    assert out["pos"] == ""
    assert out["examples"] == [{"source": "Fun.", "translation": "ممتع."}]
