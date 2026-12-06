"""Conflict Agent: finds overlapping fixed-time tasks."""
from datetime import timedelta


def _end(t):
    return t.start_time + timedelta(minutes=t.duration_minutes)


def find(tasks) -> list[dict]:
    fixed = sorted((t for t in tasks if t.start_time), key=lambda t: t.start_time)
    conflicts = []
    for i, a in enumerate(fixed):
        for b in fixed[i + 1:]:
            if b.start_time >= _end(a):
                break
            conflicts.append({
                "task_a": a.id, "task_b": b.id,
                "message": f'"{a.title}" overlaps with "{b.title}"',
            })
    return conflicts
