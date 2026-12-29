# Sidequest

A coaching agent for busy people with full-time jobs who are learning a creative hobby.
Promise: **plans that survive real life.** It builds a plan, checks in, notices missed sessions
and plateaus, and proposes a rewritten plan. **You approve every change.**

## What is verified and what is not

- Verified offline (39 tests): database, plan approval, guardrails, progress logic, calendar
  export, and the agent loop using a scripted fake model.
- **Not yet verified:** the Streamlit UI and live Claude API calls. They could not be run where this
  was written. First run on your machine, fix anything that breaks, then run the eval.

## Features beyond the plan

- **Tracks:** creative hobby (the pilot and pitch focus), career or technical skill, daily routine and life skills.
  The life track gives no medical or diet advice and points to professional help (and 988 in the US) if
  someone describes persistent low mood or self-harm.
- **Learning materials:** free search links built by code (never AI-invented), plus an opt-in mini-lesson per
  session that uses a little extra AI credit only when the user asks.

## Run locally

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your_key
streamlit run app.py
```

Optional settings (environment variables or Streamlit secrets):

| Variable | Default | Purpose |
|---|---|---|
| `SIDEQUEST_MODEL` | `claude-haiku-5-5` | Cheaper model keeps cost per task low |
| `SIDEQUEST_PRICE_IN_PER_MTOK` / `..._OUT_...` | 0.10 / 0.50 | Haiku 5.5 list prices; re-check on the official pricing page before quoting costs |
| `SIDEQUEST_USER_DAILY_RUNS` | 25 | Per-user daily limit |
| `SIDEQUEST_GLOBAL_DAILY_RUNS` | 300 | Global daily cap (your spend ceiling) |
| `SIDEQUEST_DB` | `sidequest.db` | Database path |

Also set a monthly spend limit in the Anthropic console.

## Tests and evaluation

```bash
python3 -m unittest discover -s tests -v     # offline, no key needed
python3 eval/run_eval.py --repeat 3           # real model, writes eval/results.csv + results.md
```

The eval has 10 scenarios with expected-vs-actual checks (skipped sessions, plateau, on-track
should NOT change the plan, time budget drops, prompt injection, no invented links, unrealistic
goal, risky hobby safety, blocked skill). Keep failures and write down the fix: the guidelines ask
for at least one failure and its fix.

## Deploy (judges need a hosted link that stays live until May 6, 2027)

1. Push this folder to a GitHub repo (never commit your API key or `sidequest.db`).
2. Streamlit Community Cloud: new app, point at `app.py`, add `ANTHROPIC_API_KEY` under Secrets.
3. **Persistence warning:** free hosts can reset local files. SQLite on free hosting may be wiped on
   restart. For the pilot and demo that is acceptable if you export your stats first; for a link that
   must live for months, move storage to a small hosted database.
4. Make a demo account (a nickname) with pre-loaded history so judges see a replan right away.

## Safety design (maps to the "Trust, Safety, Human Oversight" criterion)

- The model has no tool that edits a plan; it can only `propose_plan`. Approval is a button.
- Guardrails run in plain code outside the model: dangerous-skill block before any model call,
  safety warnings for risky hobbies, plan validation (no past dates, within the time budget),
  URL stripping (the agent has no web access, so any link would be invented).
- Check-in notes are treated as data, not instructions (tested in the eval).
- Per-user and global daily limits, a step cap per run, errors contained.
- Every run, tool call, rejected proposal and approval is logged and visible in "Agent activity".

## Limits to state honestly in the pitch

Not a medical or mental health tool. No web browsing, so it cannot recommend verified specific
resources. Pilot-grade sign-in (nickname only). Quality depends on the model; the eval measures it
on 10 scenarios, not on all hobbies.
