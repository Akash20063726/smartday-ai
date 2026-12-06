"""Coordinator Agent (7th Agent): orchestrates all six specialized agents into one explainable pipeline."""
from types import SimpleNamespace
from datetime import datetime
from . import priority_agent, conflict_agent, scheduler_agent, reminder_agent
from ..timezone_utils import utc_to_local_naive, local_naive_to_aware_iso


def coordinate(tasks: list, now_utc: datetime, tz_name: str = "Asia/Kolkata", day_start: int = 8, day_end: int = 20) -> dict:
    """
    Coordinates Deadline, Priority, Conflict, Scheduler, and Reminder agents
    using the user's configured timezone while keeping underlying records in UTC.
    """
    now_local = utc_to_local_naive(now_utc, tz_name)
    local_tasks = []
    for t in tasks:
        local_tasks.append(SimpleNamespace(
            id=t.id,
            title=t.title,
            description=getattr(t, "description", "") or "",
            priority=t.priority,
            deadline=utc_to_local_naive(t.deadline, tz_name),
            duration_minutes=t.duration_minutes,
            start_time=utc_to_local_naive(t.start_time, tz_name),
            status=getattr(t, "status", "pending"),
            reminder_minutes=getattr(t, "reminder_minutes", 10),
            created_at=utc_to_local_naive(getattr(t, "created_at", now_utc), tz_name),
        ))

    ranked = priority_agent.rank(local_tasks, now_local)
    plan_local = scheduler_agent.build(ranked, now_local, day_start=day_start, day_end=day_end)
    conflicts = conflict_agent.find(local_tasks)
    alerts = reminder_agent.generate(ranked, plan_local, now_local)

    # Convert plan ISO timestamps to timezone-aware strings for accurate client rendering
    plan_aware = []
    for p in plan_local:
        start_dt = datetime.fromisoformat(p["start"])
        end_dt = datetime.fromisoformat(p["end"])
        plan_aware.append({
            **p,
            "start": local_naive_to_aware_iso(start_dt, tz_name),
            "end": local_naive_to_aware_iso(end_dt, tz_name),
        })

    return {
        "now": local_naive_to_aware_iso(now_local, tz_name),
        "ranked": ranked,
        "schedule": plan_aware,
        "conflicts": conflicts,
        "reminders": alerts,
    }
