"""Task Agent: cleans incoming data and handles missing information."""


def normalize(data: dict) -> tuple[dict, list[str]]:
    warnings = []
    data["title"] = data["title"].strip()
    if not data.get("deadline"):
        warnings.append(
            "Missing deadline: this task ranks below dated tasks of the same priority. "
            "Add a deadline so it can be scheduled accurately."
        )
    start, deadline = data.get("start_time"), data.get("deadline")
    if start and deadline:
        from datetime import timedelta
        if start + timedelta(minutes=data["duration_minutes"]) > deadline:
            warnings.append("The fixed start time ends after the deadline.")
    return data, warnings
