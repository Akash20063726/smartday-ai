"""Deadline Agent: classifies each task by time remaining."""


def analyze(task, now) -> dict:
    if task.deadline is None:
        return {"status": "no_deadline", "hours_left": None}
    hours = (task.deadline - now).total_seconds() / 3600
    if hours < 0:
        status = "overdue"
    elif task.deadline.date() == now.date():
        status = "due_today"
    else:
        status = "upcoming"
    return {"status": status, "hours_left": round(hours, 1)}
