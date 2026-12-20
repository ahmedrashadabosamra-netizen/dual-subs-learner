"""Spaced repetition: when should a saved word come back? (a small SM-2 / Anki-style scheduler)

grade: 1 = forgot, 2 = hard, 3 = good, 4 = easy
"""
MINUTE = 60
DAY = 86400

LEARNING_STEPS = {1: 1 * MINUTE, 2: 10 * MINUTE, 3: 1 * DAY, 4: 4 * DAY}


def schedule(card: dict, grade: int, now: float) -> dict:
    """Return the new scheduling fields for a card after answering it."""
    grade = max(1, min(4, int(grade)))
    ease = card.get("ease") or 2.5
    interval = card.get("interval") or 0.0  # days
    reps = card.get("reps") or 0
    lapses = card.get("lapses") or 0

    if grade == 1:
        if reps > 0:
            lapses += 1
        reps = 0
        interval = 0.0
        ease = max(1.3, ease - 0.2)
        due = now + LEARNING_STEPS[1]
    elif reps == 0:  # new or relearning card
        if grade == 2:
            interval = 0.0
            due = now + LEARNING_STEPS[2]
        else:
            interval = LEARNING_STEPS[grade] / DAY
            reps = 1
            due = now + LEARNING_STEPS[grade]
            if grade == 4:
                ease += 0.15
    else:
        if grade == 2:
            new_interval = interval * 1.2
            ease = max(1.3, ease - 0.15)
        elif grade == 3:
            new_interval = interval * ease
        else:
            new_interval = interval * ease * 1.3
            ease += 0.15
        interval = max(new_interval, interval + 1)
        reps += 1
        due = now + interval * DAY

    return {
        "ease": round(ease, 3),
        "interval": round(interval, 4),
        "reps": reps,
        "lapses": lapses,
        "due": due,
        "last_review": now,
    }


def describe(seconds: float) -> str:
    """Arabic label for the next-review time, shown on the answer buttons."""
    if seconds < 3600:
        return f"{max(1, round(seconds / 60))} د"
    if seconds < DAY:
        return f"{round(seconds / 3600)} س"
    days = seconds / DAY
    if days < 30:
        return f"{round(days)} يوم"
    if days < 365:
        return f"{round(days / 30)} شهر"
    return f"{days / 365:.1f} سنة"


def preview(card: dict, now: float) -> dict:
    return {g: describe(schedule(card, g, now)["due"] - now) for g in (1, 2, 3, 4)}
