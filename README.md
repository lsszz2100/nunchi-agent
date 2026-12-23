# Nunchi (눈치) — a grant and competition eligibility assistant

**English** · [한국어](README.ko.md)

> A personal agent that notices without being asked, speaks only when it should, and has the next step ready.

**Entry for the 2026 LangChain Personal Agent Hackathon** · built on LangChain `deepagents`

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
python web/app.py                    # http://127.0.0.1:5057 dashboard
pytest -q                            # 28 rule, verification and dashboard tests
```

`data/runs/` holds 21 real run records. You can view the screens and records without a key.

Filter stored cards at `GET /?decision=act&q=AI` by decision (`act|watch|hold|silent`) and/or case-insensitive title or organization search. On `/d/<run_key>`, choose **리포트 내보내기** to download the Markdown report from `GET /d/<run_key>/report.md`.

**Artifacts** — [10-page handbook](docs/눈치_설명서_10p.pdf) · [3-minute demo video (2:29)](docs/눈치_시연영상_3분.mp4) · [quality gate checklist](docs/QA.md)

## 5. Running it yourself (API key required)

```bash
export GEMINI_API_KEY=...            # or OPENAI_API_KEY / ANTHROPIC_API_KEY
python -m nunchi.run batch --fresh   # replay 19 mailbox events (about 8 minutes)
python -m nunchi.run followup ev-007 --ask "send the contact an enquiry email"
python -m nunchi.run decide ev-007-f1 --reject --reason "I will send it myself"
```

- The model is chosen with `NUNCHI_PROVIDER` / `NUNCHI_MODEL`. On hitting a free-tier limit it switches automatically within `NUNCHI_MODEL_POOL`.
- **Mail is only written to a local outbox file.** Nothing actually leaves the machine (a deliberate limit so the demo never mails a real company).

## 6. Data

- `data/postings.json` — **15 real notices** (including one cross-posted on another portal). A snapshot collected on 2026-12-11 10:40 KST from Bizinfo, WibeeT, K-Startup and Soshin 24, with the source URL and an excerpt for each item.
- `data/events/batch-2026-12-11.json` — 19 mailbox events (the same notice on another portal, already-applied items, deadline changes, a profile switch). One event marked `simulated: true` demonstrates change detection.
- `data/profile.json` — two profiles (individual / business). Names and regions are placeholders.

## 7. Run records (five key cases and the rest)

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

## 8. Known limits

1. **Collection is batch replay.** Instead of live portal crawlers, the 2026-12-11 snapshot is replayed as events (the competition rules also accept local event replay). Attaching crawlers runs the same pipeline unchanged.
2. **Two K-Startup summaries have no source text.** These are left as "needs confirmation" rather than judged. That is intended behaviour, but fetching the source would let more items be judged.
3. **Free-tier model limits.** Daily request caps differ by model (500 for light models, 20 for top models), so the default model is `gemini-3.5-flash-lite`. Its accuracy is lower than the top models; the model name is recorded on every run.
4. **Typos in generated text.** In one case the agent's mail draft contained a typo (a mangled `플레이스토어`). It did not affect the judgment, but drafts need a human read.
5. **No evaluation automation.** There is no gold set for eligibility judgments. The most valuable next step is labelling 100 notices and measuring precision and recall.

## 9. Repository layout

```
nunchi/
  agent.py      Deep Agents assembly (subagents, permissions, approvals, memory)
  run.py        event runner + approve/reject CLI + run records (JSONL)
  rules.py      rule gate · quote verification · decision-evidence consistency
  tools.py      agent tools (mostly read-only; send_email behind approval)
  audit.py      fallback assessment when the agent leaves no judgment
  store.py      notices, profiles, ledger, revisions
  models.py     data schemas (Posting · Profile · Assessment · Decision)
web/            dashboard (Flask + Jinja; the screens only read records)
data/           real notice snapshots · events · run records · trace logs
docs/           10-page handbook (PDF) · application principles
skills/         two Deep Agents skills
tests/          rule engine tests
```

## 10. License and sources

- Code: MIT
- Notice data: public notices from each portal (Bizinfo, WibeeT, K-Startup, Soshin 24) excerpted on 2026-12-11. Rights in the original text belong to each institution. Judgments use only the stored snapshot.
- Font: Pretendard (SIL Open Font License)

## 11. Deploy on Railway

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/nunchi-agent?utm_medium=integration&utm_source=button&utm_campaign=nunchi-agent)

The Railway template ships the Flask dashboard together with the 21 stored run records — no API key is needed to browse. Add `GEMINI_API_KEY` (or `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`) only if you want to run new agent batches. Step-by-step guide: [docs/RAILWAY.md](docs/RAILWAY.md).
