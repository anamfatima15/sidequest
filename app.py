"""Sidequest: Streamlit interface. Run with: streamlit run app.py"""
import hmac
import json
import os
from datetime import date, timedelta

import pandas as pd
import streamlit as st

import agent
import coach_logic
import db
import guardrails
import resources

TRACKS = {
    "\U0001F3A8 Creative hobby": ("creative", "e.g. watercolor, editorial makeup, crochet, beginner guitar",
                          "e.g. paint a landscape I'd hang on my wall"),
    "\U0001F4BB Career or technical skill": ("career", "e.g. build a Python web app for my portfolio, SQL for data roles",
                                    "e.g. a deployed project on my GitHub I can show in interviews"),
    "\U0001F3E1 Daily routine and life skills": ("life", "e.g. a steady morning routine, meal planning, managing my money",
                                         "e.g. a routine I keep up most days without feeling overwhelmed"),
}

st.set_page_config(page_title="Sidequest", page_icon="\U0001F3A8", layout="centered", initial_sidebar_state="auto")


@st.cache_resource
def get_conn():
    return db.connect()


@st.cache_resource
def get_client():
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        try:
            key = st.secrets["ANTHROPIC_API_KEY"]
        except Exception:
            key = None
    if not key:
        return None
    import anthropic
    return anthropic.Anthropic(api_key=key)


COACHES = {  # key: (emoji, name, short line, picker label)
    "juno": ("\U0001F98A", "Juno", "Upbeat cheerleader: celebrates every small win.", "\U0001F98A Juno: upbeat cheerleader"),
    "sage": ("\U0001F989", "Sage", "Calm and steady: no pressure, just progress.", "\U0001F989 Sage: calm and steady"),
}
COACH_BY_LABEL = {v[3]: k for k, v in COACHES.items()}

st.markdown("""<style>
@keyframes bob {0%,100% {transform: translateY(0)} 50% {transform: translateY(-6px)}}
.coach-avatar {display:inline-block; font-size:2.6rem; animation: bob 2s ease-in-out infinite;}
.stApp {background: linear-gradient(180deg, #F4F0FF 0%, #FFFFFF 340px);}
.block-container {padding-top: 4.5rem; max-width: 760px;}
.hero {background: linear-gradient(135deg, #2B1A6E 0%, #7C4DFF 100%); color: #fff; border-radius: 20px;
       padding: 1.4rem 1.5rem; margin-bottom: 1rem; box-shadow: 0 6px 18px rgba(43,26,110,.25);}
.brand {margin: .2rem 0 0 0; line-height: 1.3;} .brand-name {font-size: 2.3rem; font-weight: 800; background: linear-gradient(90deg,#2B1A6E,#7C4DFF); -webkit-background-clip: text; background-clip: text; color: transparent;}
.brand-sub {color:#6B5FA8; margin: 0 0 1rem 0; font-size: 1.02rem;}
.floaty {font-size: 1.8rem; letter-spacing: .4rem; animation: bob 3s ease-in-out infinite;}
h2, h3 {color: #2B1A6E;}
div[data-testid="stTable"] th {background:#EDE7FF; color:#2B1A6E;}
.hero h1 {margin: 0; font-size: 2.1rem; color: #fff; padding: 0;}
.hero p {margin: .35rem 0 0 0; font-size: 1.02rem; color: #EDE7FF;}
.hero .tag {display:inline-block; background: #E8501F; color:#fff; border-radius: 999px;
            padding: .15rem .7rem; font-size: .8rem; margin-top: .6rem;}
div[data-testid="stVerticalBlockBorderWrapper"] {border-radius: 16px; background: #fff;
            box-shadow: 0 2px 10px rgba(43,26,110,.08);}
.stButton > button, .stFormSubmitButton > button, .stDownloadButton > button {
            border-radius: 999px; font-weight: 600; padding: .45rem 1.2rem; border: 1px solid #7C4DFF;}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"],
.stFormSubmitButton > button, .stButton > button:hover {background:#7C4DFF; color:#fff; border-color:#7C4DFF;}
div[role="radiogroup"] {gap: .4rem;}
div[role="radiogroup"] label {background:#fff; border:1px solid #D9CCFF; border-radius: 999px;
            padding: .25rem .9rem;}
div[role="radiogroup"] label:has(input:checked) {background:#EDE7FF; border-color:#7C4DFF; font-weight:600;}
@media (prefers-color-scheme: dark) {
  .stApp {background: linear-gradient(180deg, #1A1440 0%, #0E1117 340px);}
  div[data-testid="stVerticalBlockBorderWrapper"] {background: #1B1730; box-shadow: none;}
  div[role="radiogroup"] label {background: #1B1730; border-color: #4B3A99; color: #F2EEFF;}
  div[role="radiogroup"] label:has(input:checked) {background: #33258A; border-color: #9C7DFF;}
  h2, h3 {color: #E4DAFF;}
  .brand-name {background: linear-gradient(90deg,#CDBEFF,#9C7DFF); -webkit-background-clip: text; background-clip: text;}
  .brand-sub {color: #B9A8FF;}
  div[data-testid="stTable"] th {background: #33258A; color: #F2EEFF;}
}
@media (max-width: 640px) {.hero h1 {font-size: 1.6rem;} .block-container {padding-left:1rem; padding-right:1rem;}}
</style>""", unsafe_allow_html=True)


def coach_badge(key):
    emoji, name, line, _ = COACHES.get(key, COACHES["juno"])  # all text here is fixed, not user input
    st.markdown(f'<span class="coach-avatar">{emoji}</span> **{name}**: {line}', unsafe_allow_html=True)


conn, client = get_conn(), get_client()
conn.executescript(db.SCHEMA)  # idempotent: adds any table a cached older connection lacks

st.markdown("""<div class="brand"><span class="brand-name">Sidequest</span> \U0001F3A8</div>
<div class="brand-sub">Plans that survive real life. Sidequest proposes, you decide.</div>""",
            unsafe_allow_html=True)

if client is None:
    st.error("The coaching model isn't configured (missing API key). Ask the app owner.")
    st.stop()

# ---------- sign-in (pilot-grade: nickname + PIN; no email or personal data needed) ----------
if st.session_state.get("auth_user"):
    user_id = st.session_state["auth_user"]
else:
    with st.container(border=True):  # main page, not the sidebar: phones hide the sidebar
        st.subheader("Who are you?")
        user_id = st.text_input("Your nickname (no real name needed)", key="nick_input").strip().lower()
        if not user_id:
            st.info("Enter a nickname to start. Use the same one next time to come back.")
            st.stop()
        if st.session_state.get("auth_user") != user_id:
            if not db.account_exists(conn, user_id):
                if db.count_plans(conn, user_id):
                    st.info("This nickname has plans but no PIN yet. If they are yours, set a PIN now.")
                else:
                    st.info("New nickname. Choose a PIN so nobody else can open your plans.")
                with st.form("create_pin"):
                    p1 = st.text_input(f"Choose a PIN ({db.PIN_MIN}+ characters)", type="password")
                    p2 = st.text_input("Repeat PIN", type="password")
                    go = st.form_submit_button("Create and continue")
                if go:
                    if len(p1) < db.PIN_MIN:
                        st.error(f"Use at least {db.PIN_MIN} characters.")
                    elif p1 != p2:
                        st.error("The two PINs don't match.")
                    elif db.create_account(conn, user_id, p1):
                        st.session_state["auth_user"] = user_id
                        st.rerun()
                    else:
                        st.error("Someone just took that nickname. Pick another.")
            else:
                with st.form("enter_pin"):
                    pin = st.text_input("Enter your PIN", type="password")
                    go = st.form_submit_button("Continue")
                if go:
                    ok, msg = db.check_pin(conn, user_id, pin)
                    if ok:
                        st.session_state["auth_user"] = user_id
                        st.rerun()
                    else:
                        st.error(msg)
                st.caption("Forgot your PIN? Use a new nickname.")
            st.caption("This is a pilot PIN, not a real password. Don't reuse one from another site.")
            st.stop()

plans = db.list_plans(conn, user_id)
# Numbered 1, 2, 3 per user, oldest first, so numbers restart for each user and close up
# after a delete. (The database id is internal and is never shown.)
options = {f"{i}. {p['skill']}": p["id"] for i, p in enumerate(reversed(plans), 1)}
choices = ["+ New plan"] + list(options)
if "_goto" in st.session_state:  # jump to a plan id, or back to "+ New plan" (set before the widget)
    target = st.session_state.pop("_goto")
    st.session_state["plan_choice"] = next((k for k, v in options.items() if v == target),
                                           "+ New plan")
if st.session_state.get("plan_choice") not in choices:  # first visit, stale label, or other user
    st.session_state["plan_choice"] = list(options)[-1] if options else "+ New plan"  # newest plan
with st.sidebar:
    st.markdown("### Your sidequests")
    st.caption(f"Signed in as **{user_id}**")
    choice = st.selectbox("Your plans", choices, key="plan_choice") if options else "+ New plan"
    st.caption(f"Plans: {len(plans)} of {agent.MAX_PLANS_PER_USER}")
    st.caption(f"Coaching runs left today: {max(0, agent.USER_DAILY_RUNS - db.runs_today(conn, user_id))}")
    st.caption("Don't enter sensitive personal information. Sidequest is a coach, not a medical "
               "or mental health service.")
    if st.button("Switch user"):
        for k in ("auth_user", "nick_input", "plan_choice", "view", "_last", "_goto"):
            st.session_state.pop(k, None)
        st.rerun()
if not options:
    choice = "+ New plan"
st.caption("Switch plans from the menu arrow at the top left. Don't enter sensitive personal "
           "information: Sidequest is a coach, not a medical or mental health service.")

plan_id = options.get(choice)
if plan_id is not None and st.button("+ Start another sidequest"):
    st.session_state["_goto"] = "+ New plan"
    st.rerun()


def show_table(rows):
    """A plain table: crisp text and full wrapped descriptions (st.dataframe draws on a canvas,
    which can look blurry and cuts long text off)."""
    st.table(pd.DataFrame(rows).set_index("Date"))


def render_result(res, coach="juno"):
    if res.get("outcome") != "ok":
        st.error(res["text"])
    else:
        with st.chat_message("assistant", avatar=COACHES.get(coach, COACHES["juno"])[0]):
            st.write(res["text"])
    if res.get("proposals"):
        st.success("New proposal waiting for your approval. Open the Plan view to review it.")


def show_result(res):
    """Tabs are drawn top to bottom, so anything the agent just changed would be missing from tabs
    drawn earlier. Save the result, reload the page, and show it above the tabs."""
    st.session_state["_last"] = res
    st.rerun()


def guard(fn, *a, **k):
    try:
        with st.spinner("Your coach is working..."):
            return fn(*a, **k)
    except agent.LimitReached as e:
        st.warning(str(e))
        return None


# ---------- new plan ----------
if plan_id is None:
    st.subheader("\u2728 Start a new sidequest")
    track_label = st.radio("What kind of sidequest?", list(TRACKS), horizontal=True)
    track, skill_hint, goal_hint = TRACKS[track_label]
    mode = st.radio("How much detail?", ["Quick plan", "Detailed plan"], horizontal=True)
    quick = mode == "Quick plan"
    materials = ""
    if quick:
        with st.form("quick"):
            what = st.text_area("What do you want to get done?", height=90,
                                placeholder="e.g. finish my two Udemy courses, learn watercolor basics, "
                                            "set up a morning routine")
            by = st.date_input("Finish by", value=date.today() + timedelta(days=7),
                               min_value=date.today(), max_value=date.today() + timedelta(days=182))
            days = st.multiselect("Which days can you work on it?",
                                  ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
                                  default=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
            mins = st.select_slider("Minutes you can spend on a day you work", options=[15, 30, 45, 60, 90, 120, 180, 240],
                                    value=60)
            materials = st.text_area("Courses or books? Paste the section titles (optional)", height=80,
                                     max_chars=6000)
            go = st.form_submit_button("\u2728 Make my plan")
        if go:
            span = [date.today() + timedelta(days=i) for i in range((by - date.today()).days + 1)]
            names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            usable = [d for d in span if names[d.weekday()] in days]
            weeks = max(1, -(-len(span) // 7))
            per_week = len(usable) if len(span) < 7 else len(days)
            hours = max(0.5, round(mins * per_week / 60 * 2) / 2)
            skill = (what.strip().splitlines() or [""])[0][:70]
            goal = f"Finish by {by.isoformat()}: {what.strip()}"[:300]
            constraints = (f"HARD DEADLINE {by.isoformat()} ({len(span)} days from today). Work days: "
                           f"{', '.join(days) or 'none'}. About {mins} minutes per work day. "
                           f"Every session must be on or before the deadline.")
            level = "Some experience"
            coach_label = list(COACH_BY_LABEL)[0]
            if not days or not usable:
                st.warning("Pick at least one day that falls before your finish date.")
                go = False
    else:
        with st.form("intake"):
            skill = st.text_input("What do you want to learn or build?", placeholder=skill_hint)
            goal = st.text_area("What would success look like?", placeholder=goal_hint)
            c1, c2 = st.columns(2)
            hours = c1.number_input("Hours per week you can realistically spare", 0.5, 40.0, 3.0, 0.5)
            weeks = c2.number_input("How many weeks?", 1, 26, 8)
            level = st.selectbox("Experience", ["Complete beginner", "Some experience", "Intermediate"])
            constraints = st.text_input("Constraints", placeholder="e.g. only weeknights after 8pm, "
                                        "small apartment, tight budget")
            materials = st.text_area("Using a course or book? Paste its outline (optional)", height=120,
                                     max_chars=6000,
                                     placeholder="Section and lecture titles, one per line. The coach will "
                                                 "build your plan around them and tell you what you can skip.")
            coach_label = st.radio("Pick your coach", list(COACH_BY_LABEL), horizontal=True)
            go = st.form_submit_button("\u2728 Build my plan")
    if go:
        if not skill.strip() or not goal.strip():
            st.warning("Please fill in the skill and the goal.")
        else:
            res = guard(agent.start_plan, client, conn, user_id,
                        dict(skill=skill.strip(), goal=goal.strip(), hours_per_week=hours,
                             weeks=weeks, level=level, constraints=constraints.strip(),
                             track=track, materials=materials.strip(), sprint=quick,
                             coach=COACH_BY_LABEL[coach_label]))
            if res:
                if res["blocked"]:
                    st.error(res["message"])
                else:
                    st.session_state["_flash"] = res["warnings"]
                    st.session_state["_goto"] = res["plan_id"]
                    st.rerun()
    st.stop()

plan = db.get_plan(conn, plan_id)
last = st.session_state.pop("_last", None)
if last:
    render_result(last, plan["coach"])
# ---------- status banner: the app notices where you stand (plain code, no AI cost) ----------
_sessions = db.list_sessions(conn, plan_id)
_analysis = coach_logic.analyze_progress(_sessions, db.list_checkins(conn, plan_id), date.today())
_overdue = sum(1 for s_ in _sessions if s_["status"] == "planned"
               and s_["scheduled_date"] < date.today().isoformat())
_banner = coach_logic.status_banner(_analysis, _overdue, len(db.list_proposals(conn, plan_id, "pending")))
if _banner:
    _level, _msg, _offer = _banner
    (st.warning if _level == "warning" else st.info)(_msg)
    if _offer and st.button("Review my plan with the coach", key="banner_review"):
        _res = guard(agent.weekly_review, client, conn, user_id, plan_id)
        if _res:
            render_result(_res, plan["coach"])

# Owner-only: the Pilot stats tab exists only after the owner enters ADMIN_CODE (sidebar).
owner_code = os.environ.get("ADMIN_CODE")
if not owner_code:
    try:
        owner_code = st.secrets["ADMIN_CODE"]
    except Exception:
        owner_code = None
owner_ok = False
if owner_code:
    with st.sidebar.expander("Owner"):
        _code = st.text_input("Owner code", type="password", key="owner_code")
        owner_ok = bool(_code) and hmac.compare_digest(_code.encode(), str(owner_code).encode())
        if _code and not owner_ok:
            st.error("Wrong code.")
        if owner_ok:
            _who = st.text_input("Reset PIN for nickname", key="reset_who").strip().lower()
            if _who and st.button("Reset this PIN", key="reset_btn"):
                db.reset_account(conn, _who)
                st.success(f"PIN cleared for '{_who}'. They can set a new one.")
VIEWS = ["\U0001F4C5 Plan", "\u2705 Check in", "\U0001F4AC Coach", "\U0001F50D Agent activity"] + (["\U0001F4CA Pilot stats"] if owner_ok else [])
if st.session_state.get("view") not in VIEWS:
    st.session_state.pop("view", None)
# Only the chosen view is drawn, so it always reads fresh data and a coach reply stays where it was asked.
view = st.radio("View", VIEWS, horizontal=True, key="view", label_visibility="collapsed")

# ---------- plan ----------
if view == VIEWS[0]:
    for w in st.session_state.pop("_flash", []):
        st.warning(w)
    _msg = st.session_state.pop("_celebrate", None)
    if _msg:
        st.balloons()
        st.toast(_msg, icon="\U0001F389")
    st.subheader(f"{plan['skill']}: {plan['goal']}")
    st.caption(f"{plan['hours_per_week']} h/week for {plan['weeks']} weeks")
    coach_badge(plan["coach"])
    pending = db.list_proposals(conn, plan_id, "pending")
    for p in pending:
        with st.container(border=True):
            st.markdown(f"### Proposed change ({p['kind']})")
            st.write(p["rationale"])
            show_table([{"Date": s["scheduled_date"], "Session": s["title"],
                         "Minutes": s["duration_min"], "What to do": s["description"]}
                        for s in p["sessions"]])
            a, b = st.columns(2)
            if a.button("\U0001F44D Approve", key=f"ap{p['id']}"):
                db.approve_proposal(conn, p["id"])
                st.session_state["_celebrate"] = "Plan updated. Nice work!"
                st.rerun()
            fb = b.text_input("Or tell the coach what to change", key=f"fb{p['id']}")
            if b.button("Reject and ask for changes", key=f"rj{p['id']}"):
                db.reject_proposal(conn, p["id"], fb)
                if fb.strip():
                    res = guard(agent.chat, client, conn, user_id, plan_id,
                                f"I rejected your last proposal. Please revise it. My feedback: {fb}")
                    if res:
                        show_result(res)
                st.rerun()
    sessions = db.list_sessions(conn, plan_id)
    if sessions:
        icon = {"done": "\u2705", "missed": "\u23ED\uFE0F", "planned": "\U0001F5D3\uFE0F"}
        show_table([{"Date": s["scheduled_date"], "Session": f"{icon.get(s['status'], '')} {s['title']}",
                     "Minutes": s["duration_min"], "What to do": s["description"]} for s in sessions])
        lessons = db.get_lessons(conn, plan_id)
        upcoming = [s for s in sessions if s["status"] == "planned"][:8]
        if upcoming:
            st.markdown("#### Learning materials")
            st.caption("Search links are always free (built by the app, not the AI). A mini-lesson "
                       "written by the coach uses a little extra AI credit, so it only runs when you ask.")
            for s in upcoming:
                with st.expander(f"{s['scheduled_date']}: {s['title']}"):
                    for label, url in resources.search_links(plan["skill"], s["title"]):
                        st.markdown(f"- [{label}]({url})")
                    if s["id"] in lessons:
                        st.markdown(lessons[s["id"]])
                    elif st.button("Write me a mini-lesson", key=f"ls{s['id']}"):
                        res = guard(agent.write_lesson, client, conn, user_id, plan_id, s)
                        if res and res["outcome"] == "ok":
                            st.rerun()
                        elif res:
                            show_result(res)
        if st.button("Ask the coach to prepare a calendar file"):
            res = guard(agent.chat, client, conn, user_id, plan_id,
                        "Please prepare a calendar file of my upcoming sessions at 19:00.")
            if res:
                show_result(res)
        ics_text = db.latest_export(conn, plan_id)
        if ics_text:
            st.download_button("Download calendar (.ics)", ics_text, "sidequest.ics", "text/calendar")
    elif not pending:
        st.info("No plan yet. Ask the coach in the Coach tab.")
    with st.expander("Course or book outline"):
        st.caption("Paste the course description and its section and lecture titles (up to 6,000 "
                   "characters). The coach schedules lectures by title, flags what your goal doesn't "
                   "need, and fills gaps. It only knows what you paste, not the lessons themselves.")
        outline = st.text_area("Outline", value=plan.get("materials") or "", height=200,
                               max_chars=6000, key=f"outline{plan_id}")
        if st.button("Save outline and ask the coach to adjust my plan", key=f"saveol{plan_id}"):
            db.update_materials(conn, plan_id, user_id, outline.strip())
            res = guard(agent.chat, client, conn, user_id, plan_id,
                        "I updated my course outline (see the materials field in get_progress). "
                        "Please propose a plan built around it: schedule its lectures by their "
                        "titles, skip what my goal doesn't need, and fill the gaps it doesn't cover.")
            if res:
                show_result(res)
    with st.expander("Delete this plan"):
        sure = st.checkbox("Yes, permanently delete this plan, its check-ins and its lessons",
                           key=f"sure{plan_id}")
        if st.button("Delete plan", disabled=not sure, key=f"del{plan_id}"):
            db.delete_plan(conn, plan_id, user_id)
            st.session_state["_goto"] = "+ New plan"
            st.rerun()

# ---------- check in ----------
if view == VIEWS[1]:
    st.subheader("\U0001F4DD How did it go?")
    today_iso = date.today().isoformat()
    open_sessions = [s for s in db.list_sessions(conn, plan_id)
                     if s["status"] == "planned" and s["scheduled_date"] <= today_iso]
    if not open_sessions:
        st.info("Nothing to check in on right now.")
    else:
        labels = {f"{s['scheduled_date']}: {s['title']}": s for s in open_sessions}
        sel = labels[st.selectbox("Session", list(labels))]
        did = st.radio("Did you do it?", ["Yes", "No, skipped"], horizontal=True) == "Yes"
        minutes = st.number_input("Minutes spent", 0, 240, sel["duration_min"]) if did else None
        progress = st.slider("How much progress did it feel like? (1 = none, 5 = a lot)", 1, 5, 3) if did else None
        note = st.text_area("Anything the coach should know? (what got in the way, what felt hard)")
        if st.button("Save check-in"):
            db.record_checkin(conn, plan_id, sel["id"], did, minutes, progress, note[:500])
            if did:
                st.balloons()
                st.toast("Session done. Nice one!", icon="\U0001F525")
            else:
                st.toast("Logged. Skipping is fine, your coach will adapt.", icon="\U0001F499")
            st.success("Saved.")
    if st.button("Run my weekly review"):
        res = guard(agent.weekly_review, client, conn, user_id, plan_id)
        if res:
            render_result(res, plan["coach"])

# ---------- coach chat ----------
if view == VIEWS[2]:
    msg = st.text_area("Ask your coach anything, or tell them what changed (e.g. 'I'm working late "
                       "this month, only 2 hours a week')", max_chars=800)
    if st.button("Send") and msg.strip():
        res = guard(agent.chat, client, conn, user_id, plan_id, msg.strip())
        if res:
            render_result(res, plan["coach"])

# ---------- agent activity ----------
if view == VIEWS[3]:
    st.caption("Everything the agent did, so you can see why it proposed what it did.")
    for l in db.list_logs(conn, plan_id, 100):
        st.text(f"{l['run_id']}  {l['event']:<28} {l['detail'] or ''}")

# ---------- stats ----------
if owner_ok and view == VIEWS[4]:
    s = db.run_stats(conn)
    c = st.columns(4)
    c[0].metric("Agent runs", s["runs"])
    c[1].metric("Completed OK", "-" if s["completion_rate"] is None else f"{s['completion_rate']:.0%}")
    c[2].metric("Avg seconds/run", "-" if s["avg_seconds"] is None else f"{s['avg_seconds']:.1f}")
    c[3].metric("Avg cost/run (USD)", "-" if s["avg_cost_usd"] is None else f"${s['avg_cost_usd']:.4f}")
    st.write(f"Proposals: {s['proposals']} total, {s['approved']} approved, {s['rejected']} rejected, "
             f"{s['pending']} pending. Human-intervention rate: "
             f"{'-' if s['human_intervention_rate'] is None else format(s['human_intervention_rate'], '.0%')}")
    st.caption("Cost uses the price variables set on the server; verify them against the official "
               "pricing page before quoting.")
    with st.expander("Export pilot data"):
        st.caption("Anonymised (users become u1, u2...), with no goals, notes or plan text.")
        for name, rows in db.export_tables(conn).items():
            st.download_button(f"Download {name}.csv", db.rows_to_csv(rows), f"{name}.csv", "text/csv",
                               key=f"dl_{name}")
