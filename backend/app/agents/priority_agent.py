"""Priority Agent: rule-based ranking.

score = priority weight x 10 + urgency bonus
  urgency: overdue +50 | <=24h +30 | <=72h +15 | <=7d +5 | none/later 0
Tie-break (equal score): earlier deadline -> shorter task -> created first.
Tasks without a deadline sort after dated tasks in a tie.
"""
from datetime import datetime
from .deadline_agent import analyze

WEIGHT = {"high": 3, "medium": 2, "low": 1}


def _urgency(status, hours):
    if status == "overdue":
        return 50
    if hours is None:
        return 0
    return 30 if hours <= 24 else 15 if hours <= 72 else 5 if hours <= 168 else 0


def rank(tasks, now) -> list[dict]:
    rows = []
    for t in tasks:
        d = analyze(t, now)
        score = WEIGHT.get(t.priority, 2) * 10 + _urgency(d["status"], d["hours_left"])
        rows.append((t, d, score))
    rows.sort(key=lambda r: (-r[2], r[0].deadline or datetime.max, r[0].duration_minutes, r[0].id or 0))
    out = []
    for i, (t, d, score) in enumerate(rows):
        reason = f"{t.priority} priority, {d['status'].replace('_', ' ')}"
        if i and rows[i - 1][2] == score:
            reason += " (tie broken by deadline, then shorter duration, then creation order)"
        out.append({"task": t, "rank": i + 1, "score": score, "reason": reason, **d})
    return out
