# Nunchi (눈치) — a grant and competition eligibility assistant

**English** · [한국어](README.ko.md) · [日本語](README.ja.md) · [简体中文](README.zh.md)

> A personal agent that notices without being asked, speaks only when it should, and has the next step ready.

**Entry for the 2026 LangChain Personal Agent Hackathon** · built on LangChain `deepagents`

[![CI](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-3776ab.svg)](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml)
[![GitHub stars](https://img.shields.io/github/stars/lsszz2100/nunchi-agent?style=social)](https://github.com/lsszz2100/nunchi-agent/stargazers)

---

## 1. What it removes

A solo business owner or freelancer meets dozens of grant and competition notices a week. Only a few are actually open to them, yet **reading each one, checking eligibility and confirming the deadline** repeats every time. Nunchi removes that loop.

| Before (one week) | With Nunchi |
| --- | --- |
| Open 20 notices and read the requirements (about 90 minutes) | The agent reads them first as they arrive in the mailbox |
| Write deadlines down separately | If a deadline is within two weeks it drafts the calendar entry |
| Spend time on notices you do not qualify for | Ineligible, closed and duplicate items are **recorded, not announced** |
| Write the application from scratch | A checklist and a draft are waiting (30 minutes of editing to submit) |
| Wonder whether to send an enquiry email | The draft is prepared and sent **only after approval** |

Target user (example profile): an AI and coding instructor who also produces content alone. They have a few hours on weekday evenings and weekends, and do not apply where there is a fee or where on-site residency is required.

## 2. Core principles

1. **With no new fact, stay quiet.** Passed deadlines, duplicate postings, already-applied items and ineligible notices are recorded without calling the model at all (12 of 21 cases stayed silent with zero model calls).
2. **When it speaks, it brings the evidence.** Every eligibility decision carries a quote from the notice, and the server re-checks that the quote actually appears in the source. If that check fails, the decision drops to "needs confirmation".
3. **Outward actions come after approval.** Sending mail stops at `interrupt_on`. If the user declines, nothing is sent, and the decision is recorded so the agent does not suggest it again.

## 3. How Deep Agents is used

The harness is built with `create_deep_agent`, and judgment is split into three stages: **rules → agent → post-verification**.

```
mailbox event
   │
   ├─ ① rule gate (0 LLM calls)          nunchi/rules.py  prefilter()
   │    deadline · duplicate · history · region · fee · on-site · source available
   │    → if any check fails it ends here. The model is not called.
   │
   ├─ ② Deep Agents (create_deep_agent)
   │    main agent   : confirm source with read tools → delegate to subagents → save artifacts
   │    eligibility auditor : eligibility JSON with source quotes (axis/quote/satisfied)
   │    document preparer   : checklist · application draft · mail draft
   │    memory(AGENTS.md) · skills(2) · permissions · interrupt_on · checkpointer
   │
   ├─ ③ post-verification (0 LLM calls)   nunchi/rules.py  verify_requirements()
   │    re-check that quotes exist in the source and that decisions match requirement results
   │
   └─ decision = agent judgment (corrected toward the safe side on conflict with rules/verification)
        act · watch · hold · silent + artifacts + approval
```

| Deep Agents feature | How it is used here |
| --- | --- |
| `create_deep_agent` | The whole harness. The main agent carries one mailbox event to the end |
| `subagents` | `eligibility_auditor` (eligibility), `application_preparer` (document drafts) |
| `tools` | `read_posting` `read_posting_source` `read_profile` `check_history` `search_postings` `read_policy` `save_artifact` `save_assessment` `note_decision` `send_email` |
| `memory=["AGENTS.md"]` | Loads the user's preferences, speaking threshold and safety rules on every run |
| `skills=["./skills/"]` | `eligibility-audit` (eligibility comparison procedure), `application-pack` (drafting procedure) |
| `permissions` | Reading `.env`, `*secret*`, `*key*` denied; writes only under `/data/runs/**` |
| `interrupt_on` | `send_email` — cannot run before approval |
| `checkpointer` | `SqliteSaver`. A graph paused before approval resumes on the next run |
| read tools | Read the source, profile and ledger as they are, so quotes are grounded (not summaries) |

## 4. Quick look (no API key)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m nunchi.run replay          # summary of the 21 stored decisions
python -m nunchi.evaluate            # gold-set check: 21 runs against hand labels (0 LLM calls)
python web/app.py                    # http://127.0.0.1:5057 dashboard
pytest -q                            # 75 rule, verification, dashboard and evaluation tests
```

`data/runs/` holds 21 real run records. You can view the screens and records without a key.

Filter stored cards at `GET /?decision=act&q=AI` by decision (`act|watch|hold|silent`) and/or case-insensitive title or organization search. On `/d/<run_key>`, choose **리포트 내보내기** to download the Markdown report from `GET /d/<run_key>/report.md`.
Use `due=N` (0–365 days) to filter by upcoming deadline, choose `sort=due|decision|title`, and download the filtered results in that order from `/export.csv`.
Choose **마감 캘린더(.ics)** next to the CSV link to download an iCalendar file (`GET /export.ics`) with one all-day event per upcoming deadline in the same filtered order. Silent runs and past deadlines are skipped, a detected deadline extension replaces the snapshot date, and each event carries a reminder one day before. Export one run from `GET /d/<run_key>/calendar.ics`.
Choose **JSON 내보내기** next to the CSV link to download the same filtered rows as structured JSON (`GET /export.json`): `exported_at`, `count`, `total`, the active `filters`, and one object per run — `run_id`, `decision` and its Korean label, eligibility, notice, host / organizer / portal / url, `deadline` (after a detected extension), `days_left`, `next_action`, `approval_status`, verified and total quotes, `llm_calls` and `reason`.

**Artifacts** — [10-page handbook](docs/눈치_설명서_10p.pdf) · [3-minute demo video (2:29)](docs/눈치_시연영상_3분.mp4) · [quality gate checklist](docs/QA.md)

## 5. Gold-set evaluation (no API key)

The 21 stored runs are scored against a small hand-labelled gold set:
[`data/gold/eligibility-2026-12-11.jsonl`](data/gold/eligibility-2026-12-11.jsonl) — one JSON line per run with the expected decision, the expected eligibility (where an eligibility judgment applies), the gate that should block, and a one-line reason.

```bash
python -m nunchi.evaluate            # text report
python -m nunchi.evaluate --json     # JSON report (for scripts)
python -m nunchi.evaluate --strict   # exit 1 when anything is below 100%
python -m nunchi.run eval            # the same check through the main CLI
```

| Check | Result on the shipped records |
| --- | --- |
| Decision (`act` · `watch` · `hold` · `silent`) | 21 / 21 |
| Eligibility (the 8 records that reach an eligibility judgment) | 7 / 8 |
| Blocking gate on gate-silent runs | 12 / 12 |
| Gate-silent runs that used zero model calls | 12 / 12 |
| Citation quotes grounded in the notice text | 16 / 16 |

The one disagreement is left visible on purpose: on `ev-007` the record reconciles eligibility to `ineligible` (the physical prototype conflicts with the online-only preference) while the decision stays `hold` to ask one question, and the reviewer label for eligibility is `needs_check`. The evaluation reads JSON only — no model is called, so it runs in CI and in forks without a key.

## 6. Running it yourself (API key required)

```bash
export GEMINI_API_KEY=...            # or OPENAI_API_KEY / ANTHROPIC_API_KEY
python -m nunchi.run batch --fresh   # replay 19 mailbox events (about 8 minutes)
python -m nunchi.run followup ev-007 --ask "send the contact an enquiry email"
python -m nunchi.run decide ev-007-f1 --reject --reason "I will send it myself"
```

- The model is chosen with `NUNCHI_PROVIDER` / `NUNCHI_MODEL`. On hitting a free-tier limit it switches automatically within `NUNCHI_MODEL_POOL`.
- **Mail is only written to a local outbox file.** Nothing actually leaves the machine (a deliberate limit so the demo never mails a real company).

## 7. Data

- `data/postings.json` — **15 real notices** (including one cross-posted on another portal). A snapshot collected on 2026-12-11 10:40 KST from Bizinfo, WibeeT, K-Startup and Soshin 24, with the source URL and an excerpt for each item.
- `data/events/batch-2026-12-11.json` — 19 mailbox events (the same notice on another portal, already-applied items, deadline changes, a profile switch). One event marked `simulated: true` demonstrates change detection.
- `data/profile.json` — two profiles (individual / business). Names and regions are placeholders.
- `data/gold/eligibility-2026-12-11.jsonl` — 21 hand-labelled expectations used by `nunchi.evaluate`.

## 8. Run records (five key cases and the rest)

| Run | Scene | Decision | Basis |
| --- | --- | --- | --- |
| `ev-002` | New Take AI video competition (D-25) | **act** | Meets requirements and interest area → checklist, application draft, mail draft, calendar |
| `ev-016` | Deadline extension detected for the same notice | **act** | 2027-01-05 → 2027-01-12, correction notice and document draft |
| `ev-017-r1-bz-128331` | Re-judged after profile switch | **act** | Silent as "on-site required" on the individual profile → eligible on the business profile |
| `ev-004` | Hope Return Package (Homeplus damage) | silent | Ineligible — quote: "small business owners … whose business closed due to Homeplus" |
| `ev-005` | Same notice also posted on Soshin 24 | silent | Merged as duplicate (resolved to `bz-128336`) |
| `ev-007` | Red Button board game (experience requirement) | hold | "has experience building a board game" → one question to the user |
| `ev-007-f1` | "Send the email" → awaiting approval | hold → **rejected** | Stopped by `interrupt_on`, user declined → recorded in the ledger |
| `ev-018/019` | Application completed, same notice re-collected | silent | Processing history |

21 cases in total · 92 model calls · 12 of them stayed silent with no model call.

## 9. Known limits

1. **Collection is batch replay.** Instead of live portal crawlers, the 2026-12-11 snapshot is replayed as events (the competition rules also accept local event replay). Attaching crawlers runs the same pipeline unchanged.
2. **Two K-Startup summaries have no source text.** These are left as "needs confirmation" rather than judged. That is intended behaviour, but fetching the source would let more items be judged.
3. **Free-tier model limits.** Daily request caps differ by model (500 for light models, 20 for top models), so the default model is `gemini-3.5-flash-lite`. Its accuracy is lower than the top models; the model name is recorded on every run.
4. **Typos in generated text.** In one case the agent's mail draft contained a typo (a mangled `플레이스토어`). It did not affect the judgment, but drafts need a human read.
5. **The gold set is small.** `python -m nunchi.evaluate` scores the 21 stored runs against hand labels, which catches regressions on this snapshot but is not a benchmark. Labelling 100+ notices and reporting precision and recall remains the next step.

## 10. Repository layout

```
nunchi/
  agent.py      Deep Agents assembly (subagents, permissions, approvals, memory)
  run.py        event runner + approve/reject CLI + run records (JSONL)
  rules.py      rule gate · quote verification · decision-evidence consistency
  evaluate.py   gold-set evaluation (decision, eligibility, gates, citations) — no LLM
  tools.py      agent tools (mostly read-only; send_email behind approval)
  audit.py      fallback assessment when the agent leaves no judgment
  store.py      notices, profiles, ledger, revisions
  models.py     data schemas (Posting · Profile · Assessment · Decision)
web/            dashboard (Flask + Jinja; the screens only read records)
data/           real notice snapshots · events · run records · trace logs · gold labels
docs/           10-page handbook (PDF) · application principles
skills/         two Deep Agents skills
tests/          rule engine, verification, dashboard and evaluation tests
```

## 11. License and sources

- Code: MIT
- Notice data: public notices from each portal (Bizinfo, WibeeT, K-Startup, Soshin 24) excerpted on 2026-12-11. Rights in the original text belong to each institution. Judgments use only the stored snapshot.
- Font: Pretendard (SIL Open Font License)

## 12. Deploy on Railway

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/nunchi-agent?utm_medium=integration&utm_source=button&utm_campaign=nunchi-agent)

The Railway template ships the Flask dashboard together with the 21 stored run records — no API key is needed to browse. Add `GEMINI_API_KEY` (or `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`) only if you want to run new agent batches. Step-by-step guide: [docs/RAILWAY.md](docs/RAILWAY.md).

---

⭐ If Nunchi is useful to you, please **[star the repository](https://github.com/lsszz2100/nunchi-agent/stargazers)** — it helps others find it. Bugs and ideas are welcome in [Issues](https://github.com/lsszz2100/nunchi-agent/issues).
