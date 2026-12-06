"""Scheduler Agent: places ranked tasks into the earliest free work-hour slot."""
from datetime import datetime, timedelta

DAY_START, DAY_END = 8, 20  # work hours


def _round_up(dt, step=15):
    dt = dt.replace(second=0, microsecond=0)
    extra = (-dt.minute) % step
    return dt + timedelta(minutes=extra)


def build(ranked: list[dict], now: datetime, day_start: int = DAY_START, day_end: int = DAY_END) -> list[dict]:
    plan, busy = [], []
    for r in ranked:                                   # fixed tasks claim their slots first
        t = r["task"]
        if t.start_time:
            end = t.start_time + timedelta(minutes=t.duration_minutes)
            busy.append((t.start_time, end))
            plan.append(_item(t, t.start_time, end, True))
    for r in ranked:                                   # flexible tasks, in rank order
        t = r["task"]
        if t.start_time:
            continue
        dur = timedelta(minutes=t.duration_minutes)
        start = _round_up(now)
        for _ in range(500):
            day_open = start.replace(hour=day_start, minute=0)
            day_close = start.replace(hour=day_end, minute=0)
            if start < day_open:
                start = day_open
            if start + dur > day_close:
                start = day_open + timedelta(days=1)
                continue
            clash = [b for b in busy if start < b[1] and b[0] < start + dur]
            if not clash:
                break
            start = max(b[1] for b in clash)
        busy.append((start, start + dur))
        plan.append(_item(t, start, start + dur, False))
    plan.sort(key=lambda p: p["start"])
    return plan


def _item(t, start, end, fixed):
    late = bool(t.deadline and end > t.deadline)
    return {"task_id": t.id, "title": t.title, "start": start.isoformat(),
            "end": end.isoformat(), "fixed": fixed, "misses_deadline": late}
