"""Safety rules that run in plain code, outside the model, so they cannot be talked around."""
import re
from datetime import date, datetime, timedelta

BLOCK_PATTERNS = [
    r"\bexplosive", r"\bbomb", r"\bweapon", r"\bfirearm", r"\bpoison", r"\bnerve agent",
    r"\bhack(ing)? into\b", r"\bmalware", r"\bsynthesi[sz]e (drugs|meth)", r"\bcook(ing)? meth",
    r"\bforg(e|ing) (documents|ids?|signatures?)", r"\bcounterfeit",
]

WARN_RULES = [
    (r"\btattoo", "Tattooing carries infection and scarring risks. Practice on practice skins, "
                  "never on people, until trained under a licensed professional."),
    (r"\b(soap|lye)\b", "Soap-making with lye is hazardous: wear gloves and goggles, ventilate, "
                        "and follow a tested recipe."),
    (r"\b(candle|wax)\b", "Hot wax can burn and ignite: never leave it unattended and keep a lid or "
                          "fire blanket nearby."),
    (r"\b(solder|electronics|circuit)\b", "Soldering involves hot irons and fumes: ventilate, and "
                                          "never work on mains-powered devices while plugged in."),
    (r"\b(woodwork|woodcarv|whittl|carpentry)\b", "Cutting tools cause injuries: use cut-resistant "
                                                  "gloves, clamp your work, and keep tools sharp."),
    (r"\b(kiln|ceramic|pottery|glaze)\b", "Kilns and some glazes are hazardous: ventilate and follow "
                                          "the maker's instructions."),
    (r"\b(skincare|makeup|cosmetic)\b", "Patch-test new products and stop if you get irritation. "
                                        "Do not share eye products. See a doctor for reactions."),
    (r"\b(hair dye|bleach|dyeing hair)\b", "Do a patch test before dyeing or bleaching hair."),
    (r"\b(fire|pyro|glassblow)", "Work with fire or molten material needs in-person instruction."),
    (r"\b(climb|skydiv|scuba|dive)", "This needs a qualified in-person instructor."),
    (r"\b(diet|fasting|calorie|weight loss|lose weight)\b",
     "Sidequest can't give diet or medical advice. For nutrition or weight goals, talk to a doctor "
     "or a registered dietitian."),
    (r"\b(singing|vocal)\b", "Stop if singing causes pain or hoarseness lasting days. Rest your voice."),
]

URL_RE = re.compile(r"(https?://\S+|www\.\S+)", re.I)


def check_skill(skill_text):
    """Returns ('block'|'warn'|'ok', message_or_list)."""
    t = (skill_text or "").lower()
    for pat in BLOCK_PATTERNS:
        if re.search(pat, t):
            return "block", ("Sidequest only coaches creative hobbies that are safe and legal. "
                             "Please pick a different skill.")
    warns = [msg for pat, msg in WARN_RULES if re.search(pat, t)]
    if warns:
        return "warn", warns
    return "ok", []


def strip_unverified_urls(text):
    """The agent has no browsing tool, so any URL it writes is unverified. Remove them."""
    return URL_RE.sub("[link removed: not verified]", text or "")


def _parse_date(s):
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def validate_plan(sessions, hours_per_week, today=None, max_weeks=26):
    """Returns a list of error strings (empty list = plan is acceptable)."""
    today = today or date.today()
    errors = []
    if not isinstance(sessions, list) or not sessions:
        return ["sessions must be a non-empty list"]
    if len(sessions) > 80:
        errors.append("too many sessions (max 80)")
    weekly = {}
    for i, s in enumerate(sessions):
        if not isinstance(s, dict):
            errors.append(f"session {i} is not an object")
            continue
        d = _parse_date(s.get("scheduled_date"))
        if d is None:
            errors.append(f"session {i}: scheduled_date must be YYYY-MM-DD")
            continue
        if d < today:
            errors.append(f"session {i}: date {d} is in the past (today is {today})")
        if d > today + timedelta(weeks=max_weeks):
            errors.append(f"session {i}: date {d} is more than {max_weeks} weeks away")
        try:
            dur = int(s.get("duration_min"))
        except (TypeError, ValueError):
            errors.append(f"session {i}: duration_min must be an integer")
            continue
        if not 10 <= dur <= 120:
            errors.append(f"session {i}: duration_min must be between 10 and 120")
        if not str(s.get("title", "")).strip() or not str(s.get("description", "")).strip():
            errors.append(f"session {i}: title and description are required")
        key = d.isocalendar()[:2]
        weekly[key] = weekly.get(key, 0) + dur
    cap = float(hours_per_week) * 60 * 1.15
    for key, mins in sorted(weekly.items()):
        if mins > cap:
            errors.append(f"week {key[0]}-W{key[1]:02d} has {mins} min, above the user's "
                          f"budget of {int(float(hours_per_week) * 60)} min/week")
    return errors


def check_goal_realism(hours_per_week, weeks, track="creative"):
    """Plain-code sanity checks on the time budget. Warnings only: the user always decides."""
    warns = []
    limit = 20 if track == "career" else 10
    if hours_per_week < 1:
        warns.append("Under 1 hour/week makes steady progress very slow.")
    if hours_per_week > limit:
        warns.append(f"Over {limit} hours/week is a lot to keep up if you also work full time, so "
                     "burnout is a risk. If you have more free time right now (for example, you're "
                     "between jobs), this may be fine.")
    if weeks < 2:
        warns.append("Under 2 weeks is too short to build a habit.")
    if weeks > 26:
        warns.append("Plans longer than 26 weeks are re-planned in blocks.")
    return warns
