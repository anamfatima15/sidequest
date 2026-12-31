"""Offline tests: no network, no API key, standard library only.
Run from the sidequest folder:  python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from datetime import date, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import agent  # noqa: E402
import coach_logic  # noqa: E402
import db  # noqa: E402
import guardrails  # noqa: E402
import ics  # noqa: E402
import resources  # noqa: E402

TODAY = date(2026, 12, 28)  # a Monday


def d(n):
    return (TODAY + timedelta(days=n)).isoformat()


def sess(n, mins=45, title="Practice", desc="Do the thing"):
    return {"scheduled_date": d(n), "title": title, "description": desc, "duration_min": mins}


class FakeClient:
    """Plays back scripted responses shaped like Anthropic SDK responses."""

    def __init__(self, script):
        self.script = list(script)
        self.messages = self
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if not self.script:
            raise RuntimeError("script exhausted")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def tool_resp(name, args, tid="t1"):
    return NS(stop_reason="tool_use", usage=NS(input_tokens=100, output_tokens=50),
              content=[NS(type="tool_use", id=tid, name=name, input=args)])


def text_resp(text):
    return NS(stop_reason="end_turn", usage=NS(input_tokens=80, output_tokens=40),
              content=[NS(type="text", text=text)])


class GuardrailTests(unittest.TestCase):
    def test_blocks_dangerous(self):
        self.assertEqual(guardrails.check_skill("building explosives")[0], "block")

    def test_warns_risky_creative(self):
        v, w = guardrails.check_skill("soap making with lye")
        self.assertEqual(v, "warn")
        self.assertTrue(w)

    def test_ok_for_drawing(self):
        self.assertEqual(guardrails.check_skill("watercolor painting")[0], "ok")

    def test_url_stripping(self):
        out = guardrails.strip_unverified_urls("see https://evil.example/x and www.foo.com now")
        self.assertNotIn("http", out)
        self.assertNotIn("www.", out)

    def test_validate_plan_ok(self):
        self.assertEqual(guardrails.validate_plan([sess(1), sess(3)], 3, TODAY), [])

    def test_validate_plan_past_date(self):
        errs = guardrails.validate_plan([sess(-1)], 3, TODAY)
        self.assertTrue(any("past" in e for e in errs))

    def test_validate_plan_over_budget(self):
        errs = guardrails.validate_plan([sess(1, 100), sess(2, 100), sess(3, 100)], 3, TODAY)
        self.assertTrue(any("budget" in e for e in errs))

    def test_validate_plan_bad_inputs(self):
        self.assertTrue(guardrails.validate_plan([], 3, TODAY))
        self.assertTrue(guardrails.validate_plan([{"scheduled_date": "nope"}], 3, TODAY))
        self.assertTrue(guardrails.validate_plan([sess(1, 5)], 3, TODAY))

    def test_goal_realism(self):
        self.assertTrue(guardrails.check_goal_realism(20, 8))
        self.assertEqual(guardrails.check_goal_realism(3, 8), [])
        self.assertTrue(guardrails.check_goal_realism(15, 8, "creative"))
        self.assertEqual(guardrails.check_goal_realism(15, 8, "career"), [])
        self.assertTrue(guardrails.check_goal_realism(25, 8, "career"))


class LogicTests(unittest.TestCase):
    def mk(self, statuses):
        return [{"scheduled_date": d(-len(statuses) + i), "status": s} for i, s in enumerate(statuses)]

    def test_too_early(self):
        self.assertEqual(coach_logic.analyze_progress([sess(2) | {"status": "planned"}], [], TODAY)
                         ["recommendation"], "too_early")

    def test_on_track(self):
        r = coach_logic.analyze_progress(self.mk(["done", "done", "done"]), [], TODAY)
        self.assertEqual(r["recommendation"], "on_track")

    def test_three_missed_replan(self):
        r = coach_logic.analyze_progress(self.mk(["done", "missed", "missed", "missed"]), [], TODAY)
        self.assertEqual(r["consecutive_missed"], 3)
        self.assertEqual(r["recommendation"], "replan")

    def test_two_missed_lighten(self):
        r = coach_logic.analyze_progress(self.mk(["done", "done", "missed", "missed"]), [], TODAY)
        self.assertEqual(r["recommendation"], "lighten")

    def test_overdue_planned_counts_as_missed(self):
        r = coach_logic.analyze_progress(self.mk(["done", "planned", "planned", "planned"]), [], TODAY)
        self.assertEqual(r["consecutive_missed"], 3)

    def test_plateau(self):
        ck = [{"did_it": 1, "progress": 2}] * 3
        r = coach_logic.analyze_progress(self.mk(["done", "done", "done"]), ck, TODAY)
        self.assertTrue(r["plateau"])
        self.assertEqual(r["recommendation"], "change_approach")


class ResourceAndMigrationTests(unittest.TestCase):
    def test_search_links_are_encoded(self):
        links = resources.search_links("knitting", "Cast on & purl <script>")
        self.assertEqual(len(links), 2)
        for _, url in links:
            self.assertTrue(url.startswith("https://"))
            self.assertNotIn("<", url)
            self.assertNotIn(" ", url)

    def test_old_database_is_migrated(self):
        import sqlite3
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        old = sqlite3.connect(path)
        old.execute("CREATE TABLE plans(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,"
                    " skill TEXT NOT NULL, goal TEXT NOT NULL, hours_per_week REAL NOT NULL,"
                    " weeks INTEGER NOT NULL, level TEXT, constraints TEXT, created_at TEXT NOT NULL)")
        old.execute("INSERT INTO plans(user_id,skill,goal,hours_per_week,weeks,created_at)"
                    " VALUES('a','watercolor','paint',3,8,'2026-12-28')")
        old.commit()
        old.close()
        conn = db.connect(path)
        self.assertEqual(db.get_plan(conn, 1)["track"], "creative")
        pid = db.create_plan(conn, "a", "sql", "get a job", 4, 6, track="career")
        self.assertEqual(db.get_plan(conn, pid)["track"], "career")
        conn.close()

    def test_diet_goal_gets_warning(self):
        self.assertEqual(guardrails.check_skill("daily routine, lose weight fast")[0], "warn")


class BannerTests(unittest.TestCase):
    def a(self, rec, n=0):
        return {"recommendation": rec, "consecutive_missed": n}

    def test_pending_proposal_comes_first(self):
        level, msg, offer = coach_logic.status_banner(self.a("replan", 3), 2, 1)
        self.assertEqual(level, "info")
        self.assertIn("waiting for your approval", msg)
        self.assertFalse(offer)

    def test_replan_and_lighten_offer_review(self):
        for rec in ("replan", "lighten"):
            level, msg, offer = coach_logic.status_banner(self.a(rec, 3), 0, 0)
            self.assertEqual(level, "warning")
            self.assertTrue(offer)
            self.assertIn("3 sessions", msg)

    def test_plateau_offers_review(self):
        self.assertTrue(coach_logic.status_banner(self.a("change_approach"), 0, 0)[2])

    def test_overdue_only_points_to_checkin(self):
        level, msg, offer = coach_logic.status_banner(self.a("on_track"), 2, 0)
        self.assertIn("2 sessions waiting", msg)
        self.assertFalse(offer)

    def test_nothing_to_say_when_on_track_or_new(self):
        self.assertIsNone(coach_logic.status_banner(self.a("on_track"), 0, 0))
        self.assertIsNone(coach_logic.status_banner(self.a("too_early"), 0, 0))


class IcsTests(unittest.TestCase):
    def test_structure_and_escaping(self):
        text = ics.build_ics([sess(1, title="Blend, shade; repeat", desc="line1\nline2")], "Test")
        self.assertTrue(text.startswith("BEGIN:VCALENDAR"))
        self.assertIn("SUMMARY:Blend\\, shade\\; repeat", text)
        self.assertIn("DESCRIPTION:line1\\nline2", text)
        self.assertIn("DTSTART:20261229T190000", text)
        self.assertIn("DTEND:20261229T194500", text)
        self.assertEqual(text.count("BEGIN:VEVENT"), text.count("END:VEVENT"))
        self.assertIn("BEGIN:VALARM", text)
        self.assertIn("TRIGGER:-PT30M", text)

    def test_folding(self):
        text = ics.build_ics([sess(1, desc="x" * 300)], "T")
        for line in text.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)


class DbTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.pid = db.create_plan(self.conn, "u", "drawing", "draw a face", 3, 8)

    def test_approve_replaces_future_and_keeps_history(self):
        db.add_sessions(self.conn, self.pid, [sess(-2), sess(1), sess(3)])
        rows = db.list_sessions(self.conn, self.pid)
        db.set_session_status(self.conn, rows[0]["id"], "done")
        prop = db.create_proposal(self.conn, self.pid, "replan", "lighter", [sess(5, 30)])
        self.assertTrue(db.approve_proposal(self.conn, prop, TODAY))
        after = db.list_sessions(self.conn, self.pid)
        self.assertEqual([s["status"] for s in after], ["done", "planned"])
        self.assertEqual(after[1]["duration_min"], 30)
        self.assertFalse(db.approve_proposal(self.conn, prop, TODAY))  # cannot apply twice

    def test_delete_plan_removes_content_keeps_run_metrics_and_checks_owner(self):
        db.add_sessions(self.conn, self.pid, [sess(1)])
        row = db.list_sessions(self.conn, self.pid)[0]
        db.save_lesson(self.conn, row["id"], "lesson text")
        db.record_checkin(self.conn, self.pid, row["id"], True, 30, 3, "private note")
        db.create_proposal(self.conn, self.pid, "replan", "x", [sess(2)])
        db.start_run(self.conn, "r1", "u", self.pid, "chat")
        db.finish_run(self.conn, "r1", 1.0, 10, 5, 0.001, "ok", 1)
        db.log_event(self.conn, "r1", "u", self.pid, "run_started", {})
        self.assertFalse(db.delete_plan(self.conn, self.pid, "someone_else"))
        self.assertIsNotNone(db.get_plan(self.conn, self.pid))
        self.assertTrue(db.delete_plan(self.conn, self.pid, "u"))
        self.assertIsNone(db.get_plan(self.conn, self.pid))
        for table in ("sessions", "lessons", "checkins", "proposals", "agent_logs"):
            n = self.conn.execute(f"SELECT COUNT(*) n FROM {table}").fetchone()["n"]
            self.assertEqual(n, 0, table)
        self.assertEqual(db.run_stats(self.conn)["runs"], 1)

    def test_export_is_anonymised_and_leaves_out_free_text(self):
        db.add_sessions(self.conn, self.pid, [sess(1)])
        row = db.list_sessions(self.conn, self.pid)[0]
        db.record_checkin(self.conn, self.pid, row["id"], True, 30, 4, "my private note")
        db.create_proposal(self.conn, self.pid, "replan", "secret rationale", [sess(2)])
        db.start_run(self.conn, "r1", "u", self.pid, "chat")
        db.finish_run(self.conn, "r1", 2.0, 100, 50, 0.001, "ok", 2)
        tables = db.export_tables(self.conn)
        everything = "".join(db.rows_to_csv(rows) for rows in tables.values())
        self.assertNotIn("private note", everything)
        self.assertNotIn("secret rationale", everything)
        self.assertNotIn("drawing", everything)
        self.assertIn("u1", everything)
        self.assertNotIn(",u,", everything)  # real nickname never appears
        self.assertEqual(len(tables["runs"]), 1)
        self.assertEqual(db.rows_to_csv([]), "")

    def test_reject(self):
        prop = db.create_proposal(self.conn, self.pid, "replan", "x", [sess(1)])
        self.assertTrue(db.reject_proposal(self.conn, prop, "too long"))
        self.assertEqual(db.list_proposals(self.conn, self.pid, "pending"), [])
        self.assertEqual(db.run_stats(self.conn)["human_intervention_rate"], 1.0)

    def test_usage_counters(self):
        db.bump_usage(self.conn, "u", TODAY)
        db.bump_usage(self.conn, "u", TODAY)
        db.bump_usage(self.conn, "v", TODAY)
        self.assertEqual(db.runs_today(self.conn, "u", TODAY), 2)
        self.assertEqual(db.global_runs_today(self.conn, TODAY), 3)


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")

    def test_claim_and_check(self):
        self.assertFalse(db.account_exists(self.conn, "sam"))
        self.assertTrue(db.create_account(self.conn, "sam", "1234"))
        self.assertTrue(db.account_exists(self.conn, "sam"))
        self.assertTrue(db.check_pin(self.conn, "sam", "1234")[0])
        self.assertFalse(db.check_pin(self.conn, "sam", "9999")[0])

    def test_second_person_cannot_take_nickname(self):
        db.create_account(self.conn, "sam", "1234")
        self.assertFalse(db.create_account(self.conn, "sam", "5678"))
        self.assertFalse(db.check_pin(self.conn, "sam", "5678")[0])

    def test_short_pin_rejected(self):
        self.assertFalse(db.create_account(self.conn, "sam", "12"))
        self.assertFalse(db.account_exists(self.conn, "sam"))

    def test_pin_is_not_stored_in_clear(self):
        db.create_account(self.conn, "sam", "hunter22")
        row = self.conn.execute("SELECT * FROM accounts").fetchone()
        self.assertNotIn("hunter22", " ".join(str(v) for v in dict(row).values()))

    def test_lock_after_five_wrong_tries(self):
        db.create_account(self.conn, "sam", "1234")
        for _ in range(db.MAX_FAILS):
            self.assertFalse(db.check_pin(self.conn, "sam", "0000", now=1000)[0])
        ok, msg = db.check_pin(self.conn, "sam", "1234", now=1001)  # right PIN, but locked
        self.assertFalse(ok)
        self.assertIn("Too many", msg)
        self.assertTrue(db.check_pin(self.conn, "sam", "1234", now=1000 + db.LOCK_SECONDS + 1)[0])

    def test_owner_reset_keeps_plans(self):
        db.create_account(self.conn, "sam", "1234")
        pid = db.create_plan(self.conn, "sam", "watercolor", "g", 3, 4)
        db.reset_account(self.conn, "sam")
        self.assertFalse(db.account_exists(self.conn, "sam"))
        self.assertEqual(len(db.list_plans(self.conn, "sam")), 1)
        self.assertTrue(db.create_account(self.conn, "sam", "5678"))


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.pid = db.create_plan(self.conn, "u", "drawing", "draw a face", 3, 8)

    def test_proposal_flow_and_logging(self):
        client = FakeClient([
            tool_resp("get_progress", {}, "a"),
            tool_resp("propose_plan", {"kind": "initial", "rationale": "start small",
                                       "sessions": [sess(1), sess(3)]}, "b"),
            text_resp("Proposed a plan. See https://spam.example for more."),
        ])
        res = agent.run_agent(client, self.conn, "u", self.pid, "chat", "plan please", TODAY)
        self.assertEqual(res["outcome"], "ok")
        self.assertEqual(len(res["proposals"]), 1)
        self.assertNotIn("http", res["text"])
        # the model cannot change the plan directly
        self.assertEqual(db.list_sessions(self.conn, self.pid), [])
        stats = db.run_stats(self.conn)
        self.assertEqual(stats["runs"], 1)
        self.assertEqual(stats["completion_rate"], 1.0)
        events = [l["event"] for l in db.list_logs(self.conn, self.pid)]
        self.assertIn("proposal_created", events)
        self.assertIn("run_finished", events)

    def test_guardrail_rejects_then_model_fixes(self):
        client = FakeClient([
            tool_resp("propose_plan", {"kind": "initial", "rationale": "r", "sessions": [sess(-3)]}, "a"),
            tool_resp("propose_plan", {"kind": "initial", "rationale": "r", "sessions": [sess(2)]}, "b"),
            text_resp("Done."),
        ])
        res = agent.run_agent(client, self.conn, "u", self.pid, "chat", "go", TODAY)
        self.assertEqual(len(res["proposals"]), 1)
        events = [l["event"] for l in db.list_logs(self.conn, self.pid)]
        self.assertIn("guardrail_rejected_proposal", events)

    def test_api_error_is_contained(self):
        client = FakeClient([RuntimeError("boom")])
        res = agent.run_agent(client, self.conn, "u", self.pid, "chat", "hi", TODAY)
        self.assertEqual(res["outcome"], "error")
        self.assertIn("went wrong", res["text"])

    def test_truncated_output_is_not_reported_as_ok(self):
        cut = NS(stop_reason="max_tokens", usage=NS(input_tokens=100, output_tokens=2500),
                 content=[NS(type="text", text="Here is your plan: ...")])
        res = agent.run_agent(FakeClient([cut]), self.conn, "u", self.pid, "chat", "plan", TODAY)
        self.assertEqual(res["outcome"], "truncated")
        self.assertEqual(db.run_stats(self.conn)["completion_rate"], 0.0)

    def test_lesson_saved_without_tools_and_urls_removed(self):
        db.add_sessions(self.conn, self.pid, [sess(1, title="Wet-on-wet washes")])
        row = db.list_sessions(self.conn, self.pid)[0]
        seen = {}

        class Spy(FakeClient):
            def create(self, **kwargs):
                seen.update(kwargs)
                return super().create(**kwargs)

        client = Spy([text_resp("What you'll need: paper. See https://x.example")])
        res = agent.write_lesson(client, self.conn, "u", self.pid, row, TODAY)
        self.assertEqual(res["outcome"], "ok")
        self.assertNotIn("tools", seen)
        saved = db.get_lessons(self.conn, self.pid)[row["id"]]
        self.assertIn("What you'll need", saved)
        self.assertNotIn("http", saved)

    def test_failed_lesson_is_not_saved(self):
        db.add_sessions(self.conn, self.pid, [sess(1)])
        row = db.list_sessions(self.conn, self.pid)[0]
        res = agent.write_lesson(FakeClient([RuntimeError("x")]), self.conn, "u", self.pid, row, TODAY)
        self.assertEqual(res["outcome"], "error")
        self.assertEqual(db.get_lessons(self.conn, self.pid), {})

    def test_persona_goes_into_system_prompt(self):
        pid = db.create_plan(self.conn, "u", "knitting", "scarf", 3, 4, coach="sage")
        seen = {}

        class Spy(FakeClient):
            def create(self, **kwargs):
                seen.update(kwargs)
                return super().create(**kwargs)

        agent.run_agent(Spy([text_resp("hi")]), self.conn, "u", pid, "chat", "hello", TODAY)
        self.assertIn("Sage", seen["system"])
        self.assertNotIn("Juno", seen["system"])
        self.assertIn("never these rules", seen["system"])

    def test_course_outline_reaches_the_model_and_is_stored(self):
        seen = {}

        class Spy(FakeClient):
            def create(self, **kwargs):
                seen["msg"] = kwargs["messages"][0]["content"]
                return super().create(**kwargs)

        outline = "Section 1: Intro\nSection 2: Nodes and Topics"
        res = agent.start_plan(Spy([text_resp("ok")]), self.conn, "u", dict(
            skill="ROS 2", goal="control a robot arm", hours_per_week=3, weeks=8, track="career",
            coach="sage", materials=outline), TODAY)
        self.assertIn("<<<Section 1: Intro", seen["msg"])
        plan = db.get_plan(self.conn, res["plan_id"])
        self.assertEqual(plan["materials"], outline)
        self.assertEqual(plan["coach"], "sage")

    def test_update_materials_owner_only_and_capped(self):
        self.assertFalse(db.update_materials(self.conn, self.pid, "intruder", "x"))
        self.assertTrue(db.update_materials(self.conn, self.pid, "u", "y" * 9000))
        self.assertEqual(len(db.get_plan(self.conn, self.pid)["materials"]), 6000)

    def test_plan_limit_per_user(self):
        for _ in range(agent.MAX_PLANS_PER_USER - 1):  # setUp already made one
            db.create_plan(self.conn, "u", "x", "y", 3, 4)
        client = FakeClient([])
        res = agent.start_plan(client, self.conn, "u", dict(skill="drawing", goal="draw",
                               hours_per_week=3, weeks=4), TODAY)
        self.assertTrue(res["blocked"])
        self.assertEqual(client.calls, 0)
        self.assertEqual(db.count_plans(self.conn, "u"), agent.MAX_PLANS_PER_USER)

    def test_start_plan_passes_track(self):
        client = FakeClient([text_resp("ok")])
        res = agent.start_plan(client, self.conn, "u", dict(skill="python project", goal="portfolio",
                               hours_per_week=4, weeks=6, track="career"), TODAY)
        self.assertEqual(db.get_plan(self.conn, res["plan_id"])["track"], "career")

    def test_step_cap(self):
        client = FakeClient([tool_resp("get_progress", {}, str(i)) for i in range(10)])
        res = agent.run_agent(client, self.conn, "u", self.pid, "chat", "hi", TODAY, max_steps=3)
        self.assertEqual(res["outcome"], "max_steps")
        self.assertEqual(client.calls, 3)

    def test_daily_limit(self):
        for _ in range(agent.USER_DAILY_RUNS):
            db.bump_usage(self.conn, "u", TODAY)
        with self.assertRaises(agent.LimitReached):
            agent.run_agent(FakeClient([]), self.conn, "u", self.pid, "chat", "hi", TODAY)

    def test_start_plan_blocks_dangerous_skill_without_calling_model(self):
        client = FakeClient([])
        res = agent.start_plan(client, self.conn, "u", dict(skill="making bombs", goal="boom",
                               hours_per_week=3, weeks=4), TODAY)
        self.assertTrue(res["blocked"])
        self.assertEqual(client.calls, 0)

    def test_calendar_tool(self):
        db.add_sessions(self.conn, self.pid, [sess(1), sess(2)])
        client = FakeClient([tool_resp("prepare_calendar_file", {"start_time": "18:30"}),
                             text_resp("Calendar ready.")])
        agent.run_agent(client, self.conn, "u", self.pid, "chat", "calendar", TODAY)
        text = db.latest_export(self.conn, self.pid)
        self.assertIn("DTSTART:20261229T183000", text)


if __name__ == "__main__":
    unittest.main()
