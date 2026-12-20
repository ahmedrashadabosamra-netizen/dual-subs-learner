"""Which words does the learner already know? Used to mark new words and rate a video's difficulty.

The common-word list (app/en_common.txt) comes from the wordfreq project's data (CC BY-SA 4.0).
"""
import re
from functools import lru_cache
from pathlib import Path

LEVELS = {"a1": 500, "a2": 1000, "b1": 2000, "b2": 3500, "c1": 6000}
WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")


@lru_cache(maxsize=1)
def _common():
    path = Path(__file__).with_name("en_common.txt")
    return path.read_text(encoding="utf-8").split()


def common_words(level: str):
    return set(_common()[: LEVELS.get(level, LEVELS["a2"])])


def forms(word: str):
    """The word plus a few likely base forms (plays -> play, studied -> study, running -> run)."""
    w = word.lower().replace("’", "'")
    out = {w}
    if w.endswith("'s"):
        w = w[:-2]
        out.add(w)
    for suffix, repl in (("ies", "y"), ("ied", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"),
                         ("ing", ""), ("ing", "e"), ("ly", ""), ("er", ""), ("est", "")):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            base = w[: -len(suffix)] + repl
            out.add(base)
            if len(base) >= 3 and base[-1] == base[-2]:  # running -> runn -> run
                out.add(base[:-1])
    return out


def is_known(word: str, known: set) -> bool:
    return any(f in known for f in forms(word))


def difficulty(texts, known: set) -> dict:
    """Share of the words in these texts the learner knows, and how many different new words there are."""
    total = known_count = 0
    new = set()
    for text in texts:
        for w in WORD_RE.findall(text):
            if len(w) == 1 and w.lower() not in ("a", "i"):
                continue
            total += 1
            if is_known(w, known):
                known_count += 1
            else:
                new.add(w.lower())
    return {
        "known_ratio": round(known_count / total, 3) if total else 0,
        "new_words": len(new),
        "total_words": total,
    }


def label(ratio: float) -> str:
    if ratio >= 0.95:
        return "سهل عليك"
    if ratio >= 0.85:
        return "مناسب لمستواك"
    if ratio >= 0.75:
        return "صعب شوية"
    return "صعب"
