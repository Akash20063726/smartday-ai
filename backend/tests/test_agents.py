from datetime import datetime, timedelta
from types import SimpleNamespace as T
from app.agents import priority_agent, scheduler_agent, conflict_agent, task_agent

NOW = datetime(2026, 11, 26, 9, 0)


def mk(i, pri="medium", dl=None, dur=60, start=None):
    return T(id=i, title=f"t{i}", priority=pri, deadline=dl, duration_minutes=dur,
             start_time=start, created_at=NOW)


def test_1_single_task_scheduled():
    ranked = priority_agent.rank([mk(1, dl=NOW + timedelta(days=1))], NOW)
    plan = scheduler_agent.build(ranked, NOW)
    assert len(plan) == 1 and plan[0]["start"] == NOW.isoformat() and not plan[0]["misses_deadline"]


def test_2_different_deadlines_ranked():
    a = mk(1, dl=NOW + timedelta(days=6))
    b = mk(2, dl=NOW + timedelta(days=5))
    assert [r["task"].id for r in priority_agent.rank([a, b], NOW)] == [2, 1]


def test_3_equal_priority_tiebreak():
    a = mk(1, dur=90, dl=NOW + timedelta(days=10))
    b = mk(2, dur=30, dl=NOW + timedelta(days=10))
    assert [r["task"].id for r in priority_agent.rank([a, b], NOW)] == [2, 1]  # shorter first


def test_4_overdue_flagged_and_first():
    late = mk(1, pri="low", dl=NOW - timedelta(hours=5))
    high = mk(2, pri="high", dl=NOW + timedelta(days=2))
    ranked = priority_agent.rank([high, late], NOW)
    assert ranked[0]["task"].id == 1 and ranked[0]["status"] == "overdue"


def test_5_missing_deadline_handled():
    data, warns = task_agent.normalize({"title": " x ", "deadline": None, "duration_minutes": 30})
    assert warns and "deadline" in warns[0].lower()
    ranked = priority_agent.rank([mk(1), mk(2, dl=NOW + timedelta(days=30))], NOW)
    assert ranked[0]["task"].id == 2 and ranked[1]["status"] == "no_deadline"


def test_conflict_detection():
    a = mk(1, start=NOW, dur=60)
    b = mk(2, start=NOW + timedelta(minutes=30), dur=60)
    assert len(conflict_agent.find([a, b])) == 1
