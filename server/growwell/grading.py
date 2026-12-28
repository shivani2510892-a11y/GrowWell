"""Marks quiz answers. `web/src/lib/grading.ts` follows the same rules, and both are
tested against `shared/grading-cases.json`, so the score a student sees offline is the
score the hub records."""
from __future__ import annotations

import re
from typing import Any

_NUMBER = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")


def _number(value: Any) -> float | None:
    text = str(value if value is not None else "").strip().replace(",", ".")
    if "/" in text:
        top, _, bottom = text.partition("/")
        a, b = _number(top), _number(bottom)
        return a / b if a is not None and b else None
    return float(text) if _NUMBER.match(text) else None


def _text(value: Any) -> str:
    return " ".join(str(value if value is not None else "").lower().split())


def is_correct(question: dict, answer: Any) -> bool:
    kind, key = question["type"], question["answer"]
    if answer is None:
        return False
    if kind == "single":
        return type(answer) is int and answer == key
    if kind == "multi":
        return isinstance(answer, list) and sorted(set(map(str, answer))) == sorted(set(map(str, key)))
    if kind == "number":
        got, want = _number(answer), _number(key)
        return got is not None and want is not None and abs(got - want) <= question.get("tolerance", 0) + 1e-9
    if kind == "text":
        accepted = key if isinstance(key, list) else [key]
        return _text(answer) in [_text(k) for k in accepted]
    return False


def grade(quiz: dict, answers: dict) -> dict:
    results = {q["id"]: is_correct(q, answers.get(q["id"])) for q in quiz["questions"]}
    total = len(results)
    right = sum(results.values())
    return {"right": right, "total": total, "score": round(100 * right / total) if total else 0, "results": results}
