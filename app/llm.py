"""Talking to a local language model through Ollama (free, runs on this computer)."""
import json
import os
import re

import httpx

from .config import LANG_NAMES


class LLMError(Exception):
    pass


class OllamaClient:
    def __init__(self, base_url: str, model: str = "", timeout: float = 600):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def list_models(self):
        try:
            resp = httpx.get(f"{self.base_url}/api/tags", timeout=5)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError("Ollama مش شغال. افتح برنامج Ollama وجرّب تاني.") from exc
        return [m["name"] for m in resp.json().get("models", [])]

    def resolve_model(self) -> str:
        if self.model:
            return self.model
        models = self.list_models()
        if not models:
            raise LLMError("مفيش نموذج متسطّب في Ollama. شغّل الأمر: ollama pull qwen3:8b")
        self.model = models[0]
        return self.model

    def chat_json(self, system: str, user: str) -> dict:
        payload = {
            "model": self.resolve_model(),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "format": "json",
            "think": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.2},
        }
        try:
            resp = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout)
            if resp.status_code == 400 and "think" in resp.text:
                payload.pop("think")  # older Ollama or a model without thinking support
                resp = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout)
            if resp.status_code == 404:
                raise LLMError(f"النموذج '{self.model}' مش متسطّب. شغّل: ollama pull {self.model}")
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"مشكلة في الاتصال بـ Ollama: {exc}") from exc
        content = resp.json().get("message", {}).get("content", "")
        return parse_json(content)


class FakeClient:
    """Used for tests and UI demos (DSL_FAKE_LLM=1): no model needed."""

    model = "fake"

    def list_models(self):
        return ["fake"]

    def chat_json(self, system: str, user: str) -> dict:
        data = json.loads(user)
        if "lines" in data:
            return {k: f"ترجمة: {v}" for k, v in data["lines"].items()}
        if "word" in data:
            return {
                "meaning": f"معنى {data['word']}",
                "pos": "اسم",
                "base_form": data["word"].lower(),
                "explanation": "شرح تجريبي للكلمة.",
                "examples": [{"source": f"This is {data['word']}.", "translation": "هذا مثال."}],
            }
        return {
            "translation": "ترجمة تجريبية للجملة.",
            "explanation": "شرح تجريبي للقواعد.",
            "expressions": [{"phrase": "how much", "meaning": "قد إيه"}],
        }


def get_client(settings: dict):
    if os.environ.get("DSL_FAKE_LLM") == "1":
        return FakeClient()
    return OllamaClient(settings["ollama_url"], settings.get("model", ""))


_THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def parse_json(content: str) -> dict:
    content = _THINK_RE.sub("", content or "").strip()
    content = re.sub(r"^```(?:json)?|```$", "", content, flags=re.M).strip()
    try:
        data = json.loads(content)
    except ValueError:
        start, end = content.find("{"), content.rfind("}")
        if start == -1 or end <= start:
            raise LLMError("النموذج رجّع رد مش مفهوم.")
        try:
            data = json.loads(content[start : end + 1])
        except ValueError as exc:
            raise LLMError("النموذج رجّع رد مش مفهوم.") from exc
    if not isinstance(data, dict):
        raise LLMError("النموذج رجّع رد مش مفهوم.")
    return data


def _lang(code: str) -> str:
    return LANG_NAMES.get(code, code)


# ---------- translation ----------

def translate_batch(client, lines, context, src: str, tgt: str):
    """Translate subtitle lines. Returns a list the same length as `lines` (None = missing)."""
    system = (
        f"You are an expert subtitle translator from {_lang(src)} to {_lang(tgt)}. "
        "Translate every numbered subtitle line naturally and accurately, using the surrounding context. "
        "A line may be part of a sentence that continues on the next line; translate it so it reads well on its own. "
        "Keep names, brands and numbers unchanged. Do not merge, split or skip lines. "
        f"Reply with ONLY a JSON object that maps each line number (as a string) to its {_lang(tgt)} translation."
    )
    user = json.dumps(
        {"previous_lines": context, "lines": {str(i + 1): line for i, line in enumerate(lines)}},
        ensure_ascii=False,
    )
    data = client.chat_json(system, user)
    for wrapper in ("lines", "translations", "translation", "result"):
        if isinstance(data.get(wrapper), dict):
            data = data[wrapper]
            break
    out = []
    for i in range(len(lines)):
        value = data.get(str(i + 1))
        out.append(value.strip() if isinstance(value, str) and value.strip() else None)
    return out


def translate_one(client, line: str, context, src: str, tgt: str):
    return translate_batch(client, [line], context, src, tgt)[0]


# ---------- explanations ----------

def explain_word(client, word: str, sentence: str, src: str, tgt: str) -> dict:
    T = _lang(tgt)
    system = (
        f"You help a learner of {_lang(src)} whose native language is {T}. "
        "Explain the given word as it is used in the given sentence. Reply with ONLY a JSON object with keys: "
        f'"meaning" (short {T} meaning in THIS sentence), '
        f'"pos" (part of speech, in {T}), '
        f'"base_form" (dictionary form in {_lang(src)}), '
        f'"explanation" (one or two short sentences in {T} about usage or nuance), '
        f'"examples" (list of 2 objects with "source" = a new simple {_lang(src)} example sentence and "translation" = its {T} translation).'
    )
    user = json.dumps({"word": word, "sentence": sentence}, ensure_ascii=False)
    data = client.chat_json(system, user)
    examples = data.get("examples") if isinstance(data.get("examples"), list) else []
    return {
        "meaning": str(data.get("meaning", "")).strip(),
        "pos": str(data.get("pos", "")).strip(),
        "base_form": str(data.get("base_form", "")).strip(),
        "explanation": str(data.get("explanation", "")).strip(),
        "examples": [
            {"source": str(e.get("source", "")), "translation": str(e.get("translation", ""))}
            for e in examples
            if isinstance(e, dict)
        ][:3],
    }


def explain_sentence(client, sentence: str, src: str, tgt: str) -> dict:
    T = _lang(tgt)
    system = (
        f"You are a friendly {_lang(src)} teacher for a {T}-speaking learner. Reply with ONLY a JSON object with keys: "
        f'"translation" (natural {T} translation), '
        f'"explanation" (short {T} explanation of the grammar and structure of the sentence, 2-4 sentences), '
        f'"expressions" (list of objects with "phrase" = a useful phrase or idiom from the sentence in {_lang(src)} '
        f'and "meaning" = its {T} meaning; empty list if none).'
    )
    user = json.dumps({"sentence": sentence}, ensure_ascii=False)
    data = client.chat_json(system, user)
    expressions = data.get("expressions") if isinstance(data.get("expressions"), list) else []
    return {
        "translation": str(data.get("translation", "")).strip(),
        "explanation": str(data.get("explanation", "")).strip(),
        "expressions": [
            {"phrase": str(e.get("phrase", "")), "meaning": str(e.get("meaning", ""))}
            for e in expressions
            if isinstance(e, dict)
        ][:6],
    }
