"""Deterministic progress analysis. The model gets these facts instead of guessing them."""
from datetime import date


def analyze_progress(sessions, checkins, today=None):
    today = today or date.today()
    iso = today.isoformat()
    due = [s for s in sessions if s["scheduled_date"] <= iso]
    due.sort(key=lambda s: s["scheduled_date"])

    def state(s):
        if s["status"] == "done":
            return "done"
        if s["status"] == "missed" or s["scheduled_date"] < iso:
            return "missed"
        return "pending_today"

    states = [state(s) for s in due]
    resolved = [x for x in states if x != "pending_today"]
    done = sum(1 for x in resolved if x == "done")
    missed = sum(1 for x in resolved if x == "missed")
    consecutive = 0
    for x in reversed(resolved):
        if x == "missed":
            consecutive += 1
        else:
            break
    rate = done / len(resolved) if resolved else None

    ratings = [c["progress"] for c in checkins if c["did_it"] and c.get("progress") is not None]
    plateau = len(ratings) >= 3 and all(r <= 2 for r in ratings[-3:])

    if not resolved:
        rec = "too_early"
    elif consecutive >= 3 or (len(resolved) >= 4 and rate is not None and rate < 0.5):
        rec = "replan"
    elif consecutive == 2:
        rec = "lighten"
    elif plateau:
        rec = "change_approach"
    else:
        rec = "on_track"
    return {"sessions_resolved": len(resolved), "done": done, "missed": missed,
            "consecutive_missed": consecutive,
            "completion_rate": None if rate is None else round(rate, 2),
            "plateau": plateau, "recommendation": rec}


def status_banner(analysis, overdue, pending):
    """What to tell the user when they open the app. Plain code, so it costs no AI credit.
    Returns None, or (level, message, offer_review)."""
    if pending:
        s = "s" if pending > 1 else ""
        return ("info", f"You have {pending} plan change{s} waiting for your approval. "
                        "Open the Plan view to review.", False)
    rec, n = analysis["recommendation"], analysis["consecutive_missed"]
    if rec in ("replan", "lighten"):
        return ("warning", f"Your last {n} sessions are marked missed or have no check-in yet. If you "
                           "did them, check in. If life got busy, the coach can propose an easier plan.",
                True)
    if rec == "change_approach":
        return ("info", "Your last few sessions felt like little progress. Want the coach to suggest "
                        "a different approach?", True)
    if overdue:
        s = "s" if overdue > 1 else ""
        return ("info", f"{overdue} session{s} waiting for a check-in (open the Check in view).", False)
    return None
