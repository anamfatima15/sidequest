"""Minimal, dependency-free iCalendar (.ics) export."""
import hashlib
from datetime import datetime, timedelta, timezone


def _esc(s):
    return (str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line):
    """RFC 5545: lines must be folded at 75 octets."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    out, cur = [], b""
    limit = 75
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > limit:
            out.append(cur.decode("utf-8"))
            cur, limit = b"", 74  # continuation lines start with a space
        cur += b
    out.append(cur.decode("utf-8"))
    return "\r\n ".join(out)


def build_ics(sessions, plan_title, start_time="19:00", now=None, remind_min=30):
    """sessions: dicts with scheduled_date (YYYY-MM-DD), title, description, duration_min.
    Times are 'floating' (local to whoever opens the file)."""
    now = now or datetime.now(timezone.utc)
    hh, mm = (int(x) for x in start_time.split(":"))
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Sidequest//Coach//EN",
             "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_esc(plan_title)}"]
    for s in sessions:
        start = datetime.strptime(s["scheduled_date"], "%Y-%m-%d").replace(hour=hh, minute=mm)
        end = start + timedelta(minutes=int(s["duration_min"]))
        uid = hashlib.sha1(f"{plan_title}|{s['scheduled_date']}|{s['title']}".encode()).hexdigest()
        lines += ["BEGIN:VEVENT", f"UID:{uid}@sidequest",
                  f"DTSTAMP:{now.strftime('%Y%m%dT%H%M%SZ')}",
                  f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}",
                  f"DTEND:{end.strftime('%Y%m%dT%H%M%S')}",
                  f"SUMMARY:{_esc(s['title'])}", f"DESCRIPTION:{_esc(s['description'])}",
                  "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Sidequest session starting soon",
                  f"TRIGGER:-PT{int(remind_min)}M", "END:VALARM",
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"
