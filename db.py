"""SQLite storage for Sidequest. Standard library only."""
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import time
from datetime import date, datetime

DB_PATH = os.environ.get("SIDEQUEST_DB", "sidequest.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, skill TEXT NOT NULL,
  goal TEXT NOT NULL, hours_per_week REAL NOT NULL, weeks INTEGER NOT NULL,
  level TEXT, constraints TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL, scheduled_date TEXT NOT NULL,
  title TEXT NOT NULL, description TEXT NOT NULL, duration_min INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'planned');
CREATE TABLE IF NOT EXISTS proposals(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL, kind TEXT NOT NULL,
  rationale TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  feedback TEXT, created_at TEXT NOT NULL, run_id TEXT);
CREATE TABLE IF NOT EXISTS checkins(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL, session_id INTEGER,
  did_it INTEGER NOT NULL, minutes INTEGER, progress INTEGER, note TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_logs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, user_id TEXT NOT NULL,
  plan_id INTEGER, event TEXT NOT NULL, detail TEXT, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
  run_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, plan_id INTEGER, purpose TEXT,
  started REAL, seconds REAL, tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0,
  cost_usd REAL DEFAULT 0, outcome TEXT, steps INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS usage(
  day TEXT NOT NULL, user_id TEXT NOT NULL, runs INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(day, user_id));
CREATE TABLE IF NOT EXISTS lessons(
  session_id INTEGER PRIMARY KEY, content TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS accounts(
  user_id TEXT PRIMARY KEY, salt TEXT NOT NULL, pin_hash TEXT NOT NULL,
  fails INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS exports(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL, ics TEXT NOT NULL,
  created_at TEXT NOT NULL);
"""


def connect(path=None):
    conn = sqlite3.connect(path or DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(plans)")]
    for col, ddl in (("track", "TEXT NOT NULL DEFAULT 'creative'"),
                     ("coach", "TEXT NOT NULL DEFAULT 'juno'"),
                     ("materials", "TEXT NOT NULL DEFAULT ''")):
        if col not in cols:  # migration: keeps databases made by older versions working
            conn.execute(f"ALTER TABLE plans ADD COLUMN {col} {ddl}")
    conn.commit()
    return conn


PIN_MIN = 4          # characters; a PIN or a short passphrase
MAX_FAILS = 5        # wrong tries before a temporary lock
LOCK_SECONDS = 600


def _hash_pin(pin, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt_hex), 200_000).hex()


def account_exists(conn, user_id):
    return conn.execute("SELECT 1 FROM accounts WHERE user_id=?", (user_id,)).fetchone() is not None


def create_account(conn, user_id, pin):
    """Claim a nickname with a PIN. False if the PIN is too short or the nickname is taken."""
    if len(pin) < PIN_MIN:
        return False
    salt = secrets.token_hex(16)
    try:
        conn.execute("INSERT INTO accounts(user_id,salt,pin_hash,created_at) VALUES(?,?,?,?)",
                     (user_id, salt, _hash_pin(pin, salt), _now()))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def check_pin(conn, user_id, pin, now=None):
    """(ok, message). Five wrong tries lock the nickname for ten minutes."""
    now = time.time() if now is None else now
    row = conn.execute("SELECT * FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    if row is None:
        return False, "Wrong nickname or PIN."
    if row["locked_until"] > now:
        return False, "Too many wrong tries. Try again in a few minutes."
    if hmac.compare_digest(_hash_pin(pin, row["salt"]), row["pin_hash"]):
        conn.execute("UPDATE accounts SET fails=0, locked_until=0 WHERE user_id=?", (user_id,))
        conn.commit()
        return True, ""
    fails = row["fails"] + 1
    if fails >= MAX_FAILS:
        conn.execute("UPDATE accounts SET fails=0, locked_until=? WHERE user_id=?", (now + LOCK_SECONDS, user_id))
    else:
        conn.execute("UPDATE accounts SET fails=? WHERE user_id=?", (fails, user_id))
    conn.commit()
    return False, "Wrong nickname or PIN."


def reset_account(conn, user_id):
    """Owner-only: forget a PIN so the nickname can be claimed again. Plans are kept."""
    conn.execute("DELETE FROM accounts WHERE user_id=?", (user_id,))
    conn.commit()


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _rows(cur):
    return [dict(r) for r in cur.fetchall()]


# ---------- plans & sessions ----------
def create_plan(conn, user_id, skill, goal, hours_per_week, weeks, level="", constraints="",
                track="creative", coach="juno", materials=""):
    cur = conn.execute(
        "INSERT INTO plans(user_id,skill,goal,hours_per_week,weeks,level,constraints,created_at,"
        "track,coach,materials) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (user_id, skill, goal, float(hours_per_week), int(weeks), level, constraints, _now(), track,
         coach, (materials or "")[:6000]))
    conn.commit()
    return cur.lastrowid


def get_plan(conn, plan_id):
    r = conn.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
    return dict(r) if r else None


def update_materials(conn, plan_id, user_id, text):
    cur = conn.execute("UPDATE plans SET materials=? WHERE id=? AND user_id=?",
                       ((text or "")[:6000], plan_id, user_id))
    conn.commit()
    return cur.rowcount > 0


def list_plans(conn, user_id):
    return _rows(conn.execute("SELECT * FROM plans WHERE user_id=? ORDER BY id DESC", (user_id,)))


def count_plans(conn, user_id):
    return conn.execute("SELECT COUNT(*) n FROM plans WHERE user_id=?", (user_id,)).fetchone()["n"]


def delete_plan(conn, plan_id, user_id):
    """Delete a plan and everything the user wrote or received in it. Only the owner can delete.
    Anonymous run metrics (tokens, seconds, cost, outcome) are kept for evaluation, unlinked
    from the plan."""
    if not conn.execute("SELECT 1 FROM plans WHERE id=? AND user_id=?", (plan_id, user_id)).fetchone():
        return False
    ids = "(SELECT id FROM sessions WHERE plan_id=?)"
    conn.execute(f"DELETE FROM lessons WHERE session_id IN {ids}", (plan_id,))
    for table in ("sessions", "proposals", "checkins", "exports", "agent_logs"):
        conn.execute(f"DELETE FROM {table} WHERE plan_id=?", (plan_id,))
    conn.execute("UPDATE runs SET plan_id=NULL WHERE plan_id=?", (plan_id,))
    conn.execute("DELETE FROM plans WHERE id=?", (plan_id,))
    conn.commit()
    return True


def add_sessions(conn, plan_id, sessions):
    for s in sessions:
        conn.execute(
            "INSERT INTO sessions(plan_id,scheduled_date,title,description,duration_min)"
            " VALUES(?,?,?,?,?)",
            (plan_id, s["scheduled_date"], s["title"], s["description"], int(s["duration_min"])))
    conn.commit()


def list_sessions(conn, plan_id):
    return _rows(conn.execute(
        "SELECT * FROM sessions WHERE plan_id=? ORDER BY scheduled_date, id", (plan_id,)))


def set_session_status(conn, session_id, status):
    conn.execute("UPDATE sessions SET status=? WHERE id=?", (status, session_id))
    conn.commit()


def save_lesson(conn, session_id, content):
    conn.execute("INSERT OR REPLACE INTO lessons(session_id,content,created_at) VALUES(?,?,?)",
                 (session_id, content, _now()))
    conn.commit()


def get_lessons(conn, plan_id):
    rows = conn.execute("SELECT l.session_id, l.content FROM lessons l JOIN sessions s "
                        "ON s.id=l.session_id WHERE s.plan_id=?", (plan_id,)).fetchall()
    return {r["session_id"]: r["content"] for r in rows}


# ---------- check-ins ----------
def record_checkin(conn, plan_id, session_id, did_it, minutes=None, progress=None, note=""):
    conn.execute(
        "INSERT INTO checkins(plan_id,session_id,did_it,minutes,progress,note,created_at)"
        " VALUES(?,?,?,?,?,?,?)",
        (plan_id, session_id, 1 if did_it else 0, minutes, progress, note, _now()))
    if session_id:
        set_session_status(conn, session_id, "done" if did_it else "missed")
    conn.commit()


def list_checkins(conn, plan_id):
    return _rows(conn.execute("SELECT * FROM checkins WHERE plan_id=? ORDER BY id", (plan_id,)))


# ---------- proposals (human approval) ----------
def create_proposal(conn, plan_id, kind, rationale, sessions, run_id=None):
    cur = conn.execute(
        "INSERT INTO proposals(plan_id,kind,rationale,payload,created_at,run_id) VALUES(?,?,?,?,?,?)",
        (plan_id, kind, rationale, json.dumps(sessions), _now(), run_id))
    conn.commit()
    return cur.lastrowid


def list_proposals(conn, plan_id, status=None):
    q, args = "SELECT * FROM proposals WHERE plan_id=?", [plan_id]
    if status:
        q += " AND status=?"
        args.append(status)
    rows = _rows(conn.execute(q + " ORDER BY id", args))
    for r in rows:
        r["sessions"] = json.loads(r["payload"])
    return rows


def approve_proposal(conn, proposal_id, today=None):
    """Apply a pending proposal: past 'planned' sessions become 'missed', future 'planned'
    sessions are replaced by the proposed ones. Done/missed history is never rewritten."""
    today = (today or date.today()).isoformat()
    p = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
    if not p or p["status"] != "pending":
        return False
    plan_id = p["plan_id"]
    conn.execute("UPDATE sessions SET status='missed' WHERE plan_id=? AND status='planned'"
                 " AND scheduled_date<?", (plan_id, today))
    conn.execute("DELETE FROM sessions WHERE plan_id=? AND status='planned'", (plan_id,))
    add_sessions(conn, plan_id, json.loads(p["payload"]))
    conn.execute("UPDATE proposals SET status='approved' WHERE id=?", (proposal_id,))
    conn.commit()
    return True


def reject_proposal(conn, proposal_id, feedback=""):
    cur = conn.execute("UPDATE proposals SET status='rejected', feedback=? WHERE id=? AND status='pending'",
                       (feedback, proposal_id))
    conn.commit()
    return cur.rowcount > 0


# ---------- logging, runs, usage ----------
def log_event(conn, run_id, user_id, plan_id, event, detail=None):
    conn.execute("INSERT INTO agent_logs(run_id,user_id,plan_id,event,detail,ts) VALUES(?,?,?,?,?,?)",
                 (run_id, user_id, plan_id, event, json.dumps(detail, default=str), time.time()))
    conn.commit()


def list_logs(conn, plan_id, limit=200):
    return _rows(conn.execute(
        "SELECT * FROM agent_logs WHERE plan_id=? ORDER BY id DESC LIMIT ?", (plan_id, limit)))


def start_run(conn, run_id, user_id, plan_id, purpose):
    conn.execute("INSERT INTO runs(run_id,user_id,plan_id,purpose,started) VALUES(?,?,?,?,?)",
                 (run_id, user_id, plan_id, purpose, time.time()))
    conn.commit()


def finish_run(conn, run_id, seconds, tokens_in, tokens_out, cost_usd, outcome, steps):
    conn.execute("UPDATE runs SET seconds=?,tokens_in=?,tokens_out=?,cost_usd=?,outcome=?,steps=?"
                 " WHERE run_id=?", (seconds, tokens_in, tokens_out, cost_usd, outcome, steps, run_id))
    conn.commit()


def runs_today(conn, user_id, today=None):
    day = (today or date.today()).isoformat()
    r = conn.execute("SELECT runs FROM usage WHERE day=? AND user_id=?", (day, user_id)).fetchone()
    return r["runs"] if r else 0


def bump_usage(conn, user_id, today=None):
    day = (today or date.today()).isoformat()
    conn.execute("INSERT INTO usage(day,user_id,runs) VALUES(?,?,1)"
                 " ON CONFLICT(day,user_id) DO UPDATE SET runs=runs+1", (day, user_id))
    conn.commit()


def global_runs_today(conn, today=None):
    day = (today or date.today()).isoformat()
    r = conn.execute("SELECT COALESCE(SUM(runs),0) AS n FROM usage WHERE day=?", (day,)).fetchone()
    return r["n"]


def save_export(conn, plan_id, ics_text):
    conn.execute("INSERT INTO exports(plan_id,ics,created_at) VALUES(?,?,?)", (plan_id, ics_text, _now()))
    conn.commit()


def latest_export(conn, plan_id):
    r = conn.execute("SELECT ics FROM exports WHERE plan_id=? ORDER BY id DESC LIMIT 1",
                     (plan_id,)).fetchone()
    return r["ics"] if r else None


def run_stats(conn):
    """Numbers for the pitch. Everything here comes from logged runs, never estimated."""
    r = conn.execute(
        "SELECT COUNT(*) n, SUM(outcome='ok') ok, AVG(seconds) secs, AVG(cost_usd) cost,"
        " SUM(cost_usd) total_cost FROM runs WHERE outcome IS NOT NULL").fetchone()
    n = r["n"] or 0
    p = conn.execute("SELECT SUM(status='approved') a, SUM(status='rejected') r,"
                     " SUM(status='pending') p, COUNT(*) n FROM proposals").fetchone()
    resolved = (p["a"] or 0) + (p["r"] or 0)
    return {
        "runs": n,
        "completion_rate": (r["ok"] or 0) / n if n else None,
        "avg_seconds": r["secs"], "avg_cost_usd": r["cost"], "total_cost_usd": r["total_cost"],
        "proposals": p["n"] or 0, "approved": p["a"] or 0, "rejected": p["r"] or 0,
        "pending": p["p"] or 0,
        "human_intervention_rate": ((p["r"] or 0) / resolved) if resolved else None,
    }


def export_tables(conn):
    """Rows for your pitch numbers. Nicknames become u1, u2... and free text (goals, notes,
    plan content) is left out on purpose."""
    users = sorted({r[0] for r in conn.execute(
        "SELECT user_id FROM runs UNION SELECT user_id FROM plans")})
    alias = {u: f"u{i}" for i, u in enumerate(users, 1)}
    runs = [dict(user=alias[r["user_id"]], purpose=r["purpose"], seconds=round(r["seconds"] or 0, 1),
                 tokens_in=r["tokens_in"], tokens_out=r["tokens_out"],
                 cost_usd=round(r["cost_usd"] or 0, 5), outcome=r["outcome"], steps=r["steps"])
            for r in conn.execute("SELECT * FROM runs ORDER BY started")]
    proposals = [dict(user=alias[r["user_id"]], kind=r["kind"], status=r["status"],
                      created_at=r["created_at"])
                 for r in conn.execute("SELECT pr.kind, pr.status, pr.created_at, p.user_id FROM "
                                       "proposals pr JOIN plans p ON p.id=pr.plan_id ORDER BY pr.id")]
    checkins = [dict(user=alias[r["user_id"]], did_it=r["did_it"], minutes=r["minutes"],
                     progress=r["progress"], created_at=r["created_at"])
                for r in conn.execute("SELECT c.did_it, c.minutes, c.progress, c.created_at, p.user_id "
                                      "FROM checkins c JOIN plans p ON p.id=c.plan_id ORDER BY c.id")]
    return {"runs": runs, "proposals": proposals, "checkins": checkins}


def rows_to_csv(rows):
    if not rows:
        return ""
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()
