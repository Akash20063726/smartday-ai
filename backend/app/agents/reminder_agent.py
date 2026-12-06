"""Reminder Agent: turns analysis + schedule into plain-language alerts."""
from datetime import datetime


def generate(ranked: list[dict], plan: list[dict], now: datetime) -> list[dict]:
    alerts = []
    for r in ranked:
        t = r["task"]
        if r["status"] == "overdue":
            alerts.append({"level": "danger", "message": f'OVERDUE: "{t.title}" was due {abs(r["hours_left"])} h ago.'})
        elif r["hours_left"] is not None and r["hours_left"] <= 24:
            alerts.append({"level": "warn", "message": f'Due within 24 h: "{t.title}" ({r["hours_left"]} h left).'})
        elif r["status"] == "no_deadline":
            alerts.append({"level": "info", "message": f'No deadline set for "{t.title}". Add one.'})
    for p in plan:
        if p["misses_deadline"]:
            alerts.append({"level": "danger", "message": f'"{p["title"]}" is scheduled after its deadline.'})
        mins = (datetime.fromisoformat(p["start"]) - now).total_seconds() / 60
        if 0 <= mins <= 30:
            alerts.append({"level": "info", "message": f'Starting soon: "{p["title"]}" in {int(mins)} min.'})
    return alerts
