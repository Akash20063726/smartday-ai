from datetime import datetime
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import DEFAULT_TIMEZONE
from ..database import get_db
from ..models import Task, User, UserSettings
from ..schemas import AIChatIn, AIChatOut
from ..auth import get_current_user
from ..agents import coordinator_agent
from ..timezone_utils import utc_now

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post("/chat", response_model=AIChatOut)
def chat_with_assistant(
    body: AIChatIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    msg = body.message.strip().lower()
    now_utc = utc_now()

    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    tz_name = settings.timezone if settings and settings.timezone else DEFAULT_TIMEZONE
    start_hour = settings.work_start_hour if settings else 8
    end_hour = settings.work_end_hour if settings else 20

    pending = db.query(Task).filter(Task.user_id == current_user.id, Task.status == "pending").all()
    coordinated = coordinator_agent.coordinate(
        pending,
        now_utc,
        tz_name=tz_name,
        day_start=start_hour,
        day_end=end_hour,
    )
    ranked = coordinated["ranked"]
    conflicts = coordinated["conflicts"]
    plan = coordinated["schedule"]

    if any(k in msg for k in ["what should i do", "what's next", "whats next", "top priority", "next task"]):
        if not ranked:
            return {
                "reply": "You currently have no pending tasks! Enjoy your free time or add a new task using the '+ Add Task' button.",
                "suggested_actions": ["Add a new task", "Check completed tasks", "Review working hours"],
            }
        top = ranked[0]
        t = top["task"]
        dl_str = f" due {t.deadline.strftime('%b %d at %I:%M %p')}" if t.deadline else " with no deadline"
        reply = (
            f"🎯 **Your top priority right now is:** **{t.title}** (Priority Score: {top['score']})\n\n"
            f"- **Priority Level:** {t.priority.upper()}\n"
            f"- **Deadline:** {dl_str}\n"
            f"- **Estimated Duration:** {t.duration_minutes} minutes\n"
            f"- **Agent Reasoning:** {top['reason']}\n\n"
            f"SmartDay AI recommends starting this task immediately to stay ahead of your schedule."
        )
        return {
            "reply": reply,
            "suggested_actions": ["Show today's schedule", "Any conflicts?", "Explain priority formula"],
        }

    elif any(k in msg for k in ["conflict", "overlap", "clash"]):
        if not conflicts:
            return {
                "reply": "✅ **Good news!** The Conflict Agent detected **no overlapping fixed-time tasks** in your schedule today.",
                "suggested_actions": ["What should I do next?", "Show today's plan"],
            }
        details = "\n".join([f"- ⚠️ {c['message']}" for c in conflicts])
        reply = (
            f"⚠️ **Schedule Conflicts Detected ({len(conflicts)}):**\n\n{details}\n\n"
            f"**Recommendation:** Please edit the start times or durations of these tasks in the Tasks or Smart Scheduler view to prevent double-booking."
        )
        return {
            "reply": reply,
            "suggested_actions": ["Reschedule conflicting tasks", "View today's plan"],
        }

    elif any(k in msg for k in ["overdue", "late", "missed"]):
        overdue_items = [r for r in ranked if r["status"] == "overdue"]
        if not overdue_items:
            return {
                "reply": "🎉 **All clear!** You have zero overdue tasks.",
                "suggested_actions": ["What should I do next?", "Show today's schedule"],
            }
        items = "\n".join([f"- 🚨 **{r['task'].title}** (was due {abs(r['hours_left'])} hours ago)" for r in overdue_items])
        reply = (
            f"🚨 **You have {len(overdue_items)} overdue task(s):**\n\n{items}\n\n"
            f"These tasks receive a +50 urgency boost in your ranking. We recommend tackling or rescheduling them first!"
        )
        return {
            "reply": reply,
            "suggested_actions": ["Prioritize overdue tasks", "Reschedule tasks"],
        }

    elif any(k in msg for k in ["plan", "schedule", "today's plan", "timeline"]):
        if not plan:
            return {
                "reply": "There are no tasks scheduled for today. Add tasks to let the Scheduler Agent build your day automatically.",
                "suggested_actions": ["Add a new task"],
            }
        plan_lines = []
        for p in plan[:6]:
            start_dt = datetime.fromisoformat(p["start"])
            end_dt = datetime.fromisoformat(p["end"])
            tag = " (Fixed)" if p["fixed"] else ""
            late_tag = " ⚠️ Late" if p["misses_deadline"] else ""
            plan_lines.append(f"- **{start_dt.strftime('%I:%M %p')} - {end_dt.strftime('%I:%M %p')}**: {p['title']}{tag}{late_tag}")
        reply = "📅 **Today's Optimized Schedule:**\n\n" + "\n".join(plan_lines)
        if len(plan) > 6:
            reply += f"\n\n*...and {len(plan) - 6} more task(s). Visit Smart Scheduler for the full day timeline.*"
        return {
            "reply": reply,
            "suggested_actions": ["What should I do next?", "Any conflicts?"],
        }

    elif any(k in msg for k in ["how it works", "agents", "formula", "scoring", "algorithm", "explanation"]):
        reply = (
            "🧠 **SmartDay AI 7-Agent Architecture:**\n\n"
            "1. **Task Agent**: Normalizes inputs, trims titles, flags missing deadlines.\n"
            "2. **Deadline Agent**: Categorizes tasks into overdue, due today, upcoming, or no deadline.\n"
            "3. **Priority Agent**: Formula: `Score = Priority Weight × 10 + Urgency Bonus`.\n"
            "4. **Conflict Agent**: Scans all fixed-time tasks for temporal overlaps.\n"
            "5. **Scheduler Agent**: Claims fixed slots first, then packs flexible ranked tasks into free work hours.\n"
            "6. **Reminder Agent**: Issues time-based alerts, overdue warnings, and background Web Push notifications.\n"
            "7. **Coordinator Agent**: Orchestrates all six agents across your configured timezone (default `Asia/Kolkata`)."
        )
        return {
            "reply": reply,
            "suggested_actions": ["What should I do next?", "Show today's plan"],
        }

    else:
        total_pending = len(pending)
        reply = (
            f"Hello {current_user.full_name}! 👋 I am your SmartDay AI assistant.\n\n"
            f"You currently have **{total_pending} pending task(s)** in your workspace.\n"
            f"You can ask me:\n"
            f"- *'What should I work on next?'*\n"
            f"- *'Are there any schedule conflicts today?'*\n"
            f"- *'Show my today's schedule'*\n"
            f"- *'Do I have any overdue tasks?'*\n"
            f"- *'How do the 7 agents work?'*"
        )
        return {
            "reply": reply,
            "suggested_actions": ["What should I do next?", "Show today's plan", "Check conflicts"],
        }
