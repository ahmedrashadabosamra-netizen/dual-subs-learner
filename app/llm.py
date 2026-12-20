"""Talking to a local language model through Ollama (free, runs on this computer)."""
import json
import os
import re
from dataclasses import dataclass, field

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
            # num_ctx: Ollama's default context is small and would silently cut long prompts.
            "options": {"temperature": 0.2, "num_ctx": 8192},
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
        if "transcript" in data:
            return {"terms": ["API", "Astra 6.3"]}
        if "fragments" in data:
            n = len(data["fragments"])
            return {"ends": list(range(3, n + 1, 3)) + [n]}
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

@dataclass
class TranslationOptions:
    src: str = "en"
    tgt: str = "ar"
    style: str = "msa"  # msa | egyptian (only used when tgt is Arabic)
    keep_technical: bool = True
    keep_terms: list = field(default_factory=list)  # always leave these in the source language
    title: str = ""

    @classmethod
    def from_settings(cls, settings: dict, src=None, tgt=None, glossary=(), title=""):
        from .config import parse_terms

        terms = parse_terms(settings.get("keep_terms", ""))
        lowered = {t.lower() for t in terms}
        terms += [t for t in glossary if t.lower() not in lowered]
        return cls(
            src=src or settings.get("source_lang", "en"),
            tgt=tgt or settings.get("target_lang", "ar"),
            style=settings.get("translation_style", "msa"),
            keep_technical=str(settings.get("keep_technical", "1")) not in ("0", "", "false"),
            keep_terms=terms[:80],
            title=title,
        )

    def cache_tag(self) -> str:
        return f"{self.style}|{int(self.keep_technical)}|{','.join(sorted(t.lower() for t in self.keep_terms))}"


_STYLE_RULES = {
    "msa": "Write clear, simple Modern Standard Arabic that sounds natural to a native speaker, not word-for-word.",
    "egyptian": "Write natural Egyptian colloquial Arabic (عامية مصرية), the way an Egyptian would actually say it.",
}
_EXAMPLES = {
    "msa": (
        "We pushed the fix to production, and now the API responds much faster.",
        "نشرنا الـ fix على الـ production، والآن الـ API يستجيب أسرع بكثير.",
    ),
    "egyptian": (
        "We pushed the fix to production, and now the API responds much faster.",
        "رفعنا الـ fix على الـ production، ودلوقتي الـ API بيرد أسرع بكتير.",
    ),
}


def translation_rules(opts: TranslationOptions) -> str:
    S, T = _lang(opts.src), _lang(opts.tgt)
    rules = []
    if opts.tgt == "ar":
        rules.append(_STYLE_RULES.get(opts.style, _STYLE_RULES["msa"]))
    else:
        rules.append(f"Write natural, fluent {T}.")
    keep = (
        "Leave in the original "
        f"{S} spelling (Latin letters, never transliterated or translated): names of people, brands, companies, "
        "products, apps and websites; version numbers, acronyms and abbreviations; code, commands and file names"
    )
    if opts.keep_technical:
        keep += (
            "; and technical or professional terms that people in that field normally say in English "
            "(for example: API, framework, deploy, bug, cloud, prompt, dashboard, feature)"
        )
    rules.append(keep + ".")
    if opts.keep_terms:
        rules.append("Always keep these exact terms unchanged: " + ", ".join(opts.keep_terms) + ".")
    rules.append(f"Everything else must be translated into {T}. Keep numbers as digits.")
    if opts.tgt == "ar":
        ex_src, ex_tgt = _EXAMPLES.get(opts.style, _EXAMPLES["msa"])
        if opts.keep_technical:
            rules.append(f'Example: "{ex_src}" -> "{ex_tgt}"')
    return " ".join(rules)


# Characters that should never appear in an Arabic translation (small models sometimes drift into Chinese).
_FOREIGN_SCRIPT_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff]")


def looks_valid(source: str, translation, tgt: str) -> bool:
    if not isinstance(translation, str) or not translation.strip():
        return False
    if tgt not in ("zh", "ja", "ko", "ru") and _FOREIGN_SCRIPT_RE.search(translation):
        return False
    # an untouched copy of a real sentence means the model skipped it
    if translation.strip().lower() == source.strip().lower() and len(source.split()) > 4:
        return False
    return True


def translate_batch(client, lines, opts: TranslationOptions, before=(), after=()):
    """Translate subtitle lines. Returns a list the same length as `lines` (None = missing/bad)."""
    S, T = _lang(opts.src), _lang(opts.tgt)
    system = (
        f"You are an expert subtitle translator from {S} to {T}. "
        "Translate every numbered subtitle line accurately, using the video title and the surrounding lines "
        "only as context (do not translate the context). "
        "A line may be part of a sentence that continues on the next line; translate it so it reads well on its own "
        "and joins smoothly with its neighbours. Do not merge, split or skip lines. "
        + translation_rules(opts)
        + f" Reply with ONLY a JSON object that maps each line number (as a string) to its {T} translation."
    )
    payload = {"lines": {str(i + 1): line for i, line in enumerate(lines)}}
    if opts.title:
        payload["video_title"] = opts.title
    if before:
        payload["context_before"] = list(before)
    if after:
        payload["context_after"] = list(after)
    data = client.chat_json(system, json.dumps(payload, ensure_ascii=False))
    for wrapper in ("lines", "translations", "translation", "result"):
        if isinstance(data.get(wrapper), dict):
            data = data[wrapper]
            break
    out = []
    for i, line in enumerate(lines):
        value = data.get(str(i + 1))
        out.append(value.strip() if looks_valid(line, value, opts.tgt) else None)
    return out


def translate_one(client, line: str, opts: TranslationOptions, before=(), after=()):
    return translate_batch(client, [line], opts, before, after)[0]


def extract_terms(client, text: str, src: str = "en", limit: int = 40):
    """Ask the model which names / jargon in this video should stay in the original language."""
    system = (
        f"You read a {_lang(src)} video transcript and list the terms that a translator should leave untranslated: "
        "names of people, brands, products, apps, tools, programming languages and libraries, acronyms, and "
        "domain-specific technical terms that professionals say in English. Do not include ordinary words. "
        f'Reply with ONLY a JSON object: {{"terms": [up to {limit} terms, spelled exactly as in the transcript]}}.'
    )
    data = client.chat_json(system, json.dumps({"transcript": text[:12000]}, ensure_ascii=False))
    terms = data.get("terms") if isinstance(data.get("terms"), list) else []
    seen, out = set(), []
    for t in terms:
        t = str(t).strip()
        if t and len(t) <= 60 and t.lower() not in seen and t.lower() in text.lower():
            seen.add(t.lower())
            out.append(t)
    return out[:limit]


def find_sentence_ends(client, fragments, offset: int = 0):
    """Captions without punctuation: ask which fragments end a sentence. Returns absolute indices."""
    system = (
        "You get numbered fragments of an automatically generated video transcript without punctuation. "
        "Decide where each sentence ends, the way a careful subtitle editor would (a sentence is usually 5-25 words). "
        'Reply with ONLY a JSON object: {"ends": [numbers of the fragments that END a sentence]}.'
    )
    payload = {"fragments": {str(i + 1): f for i, f in enumerate(fragments)}}
    data = client.chat_json(system, json.dumps(payload, ensure_ascii=False))
    ends = data.get("ends") if isinstance(data.get("ends"), list) else []
    out = set()
    for e in ends:
        try:
            n = int(e)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= len(fragments):
            out.add(offset + n - 1)
    return out


# ---------- explanations ----------

def explain_word(client, word: str, sentence: str, opts: TranslationOptions) -> dict:
    S, T = _lang(opts.src), _lang(opts.tgt)
    system = (
        f"You help a learner of {S} whose native language is {T}. "
        "Explain the given word as it is used in the given sentence. Reply with ONLY a JSON object with keys: "
        f'"meaning" (short {T} meaning in THIS sentence; if it is a technical term that is normally kept in English, '
        f'give the {T} explanation of what it means), '
        f'"pos" (part of speech, in {T}), '
        f'"base_form" (dictionary form in {S}), '
        f'"explanation" (one or two short sentences in {T} about usage or nuance), '
        f'"examples" (list of 2 objects with "source" = a new simple {S} example sentence and "translation" = its {T} translation). '
        "For translations follow these rules: " + translation_rules(opts)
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


def explain_sentence(client, sentence: str, opts: TranslationOptions) -> dict:
    S, T = _lang(opts.src), _lang(opts.tgt)
    system = (
        f"You are a friendly {S} teacher for a {T}-speaking learner. Reply with ONLY a JSON object with keys: "
        f'"translation" ({T} translation of the sentence), '
        f'"explanation" (short {T} explanation of the grammar and structure of the sentence, 2-4 sentences), '
        f'"expressions" (list of objects with "phrase" = a useful phrase, idiom or term from the sentence in {S} '
        f'and "meaning" = its {T} meaning; empty list if none). '
        "For the translation follow these rules: " + translation_rules(opts)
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
