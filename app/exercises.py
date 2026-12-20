"""Practice items made from a video's own sentences."""
import random
import re

from . import words

_TOKEN_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
_STOP = set(
    "the a an and or but if of to in on at for with from by is are was were be been am it its this that these those "
    "i you he she we they me him her us them my your his our their not no do does did have has had will would can "
    "could should so just very there here what which who when where how all".split()
)


def _rank():
    return {w: i for i, w in enumerate(words._common())}


def cloze_items(segments, known: set, count: int = 15, seed=None):
    """Pick sentences and blank out their most useful word (rarest one the learner may not know yet)."""
    rank = _rank()
    rng = random.Random(seed)
    items = []
    for seg in segments:
        if not seg.get("translation") or len(seg["text"].split()) < 4:
            continue
        best = None
        for m in _TOKEN_RE.finditer(seg["text"]):
            w = m.group(0)
            lw = w.lower()
            if len(w) < 3 or lw in _STOP or (w[0].isupper() and m.start() > 0):  # skip names
                continue
            score = rank.get(lw, 100000)
            if not words.is_known(w, known):
                score += 50000  # prefer words the learner is still learning
            if best is None or score > best[0]:
                best = (score, m)
        if best is None:
            continue
        m = best[1]
        items.append(
            {
                "idx": seg["idx"],
                "start": seg["start"],
                "end": seg["end"],
                "before": seg["text"][: m.start()],
                "after": seg["text"][m.end() :],
                "answer": m.group(0),
                "text": seg["text"],
                "translation": seg["translation"],
            }
        )
    if len(items) > count:
        items = sorted(rng.sample(items, count), key=lambda it: it["idx"])
    return items
