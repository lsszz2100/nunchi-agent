"""눈치 대시보드 — 저장된 결정 기록을 그대로 보여 주는 화면.

화면은 실행 기록(JSON)만 읽는다. 화면에서 승인/거절을 누르면 CLI와 같은 경로
(`nunchi.run decide`)를 subprocess로 호출해 기록을 갱신한다.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, Response, abort, jsonify, render_template, request

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "data" / "runs"
EVENTS_FILE = ROOT / "data" / "events" / "batch-2026-12-11.json"
POSTINGS_FILE = ROOT / "data" / "postings.json"
PROFILE_FILE = ROOT / "data" / "profile.json"

app = Flask(__name__)

DECISION_LABEL = {"act": "개입", "watch": "관찰", "hold": "확인 필요", "silent": "침묵"}
DECISION_CLASS = {"act": "b-act", "watch": "b-watch", "hold": "b-hold", "silent": "b-silent"}
ELIG_LABEL = {"eligible": "지원 가능", "needs_check": "확인 필요", "ineligible": "대상 아님"}
ELIG_CLASS = {"eligible": "b-ok", "needs_check": "b-hold", "ineligible": "b-no"}
GATE_LABEL = {"pass": "통과", "fail": "탈락", "unknown": "미확인", "skip": "보류"}


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def load_events() -> list[dict]:
    payload = _read(EVENTS_FILE) or {"events": []}
    return payload["events"]


def load_postings() -> dict[str, dict]:
    payload = _read(POSTINGS_FILE) or {"postings": []}
    return {p["id"]: p for p in payload["postings"]}


def load_profiles() -> dict[str, dict]:
    payload = _read(PROFILE_FILE) or {"profiles": {}}
    return payload["profiles"]


def load_runs() -> list[dict]:
    order = {e["id"]: i for i, e in enumerate(load_events())}
    rows = []
    for path in sorted(RUNS.glob("*.json")):
        if path.name.endswith("-pending-email.json"):
            continue
        payload = _read(path)
        if not payload or "decision" not in payload:
            continue
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", payload.get("run_id") or ""):
            continue
        payload["_order"] = (order.get(payload.get("event_id", ""), 99), payload.get("posting_title", ""))
        payload["_path"] = path.name
        rows.append(payload)
    rows.sort(key=lambda r: r["_order"])
    return rows


def view(run: dict, postings: dict[str, dict], events: list[dict]) -> dict:
    posting = postings.get(run.get("posting_id") or "", {})
    event = next((e for e in events if e["id"] == run.get("event_id")), {})
    days = run.get("days_left")
    if type(days) is not int:
        days = None
        dday = ""
    elif days >= 0:
        dday = f"D-{days}"
    else:
        dday = f"{abs(days)}일 경과"
    pending = _read(RUNS / f"{run['run_id']}-pending-email.json") if run.get("approval", {}).get("status") == "pending" else None
    artifacts = []
    for art in run.get("artifacts", []):
        body = art.get("body", "")
        artifacts.append({**art, "preview": body[:280] + ("…" if len(body) > 280 else "")})
    return {
        **run,
        "days_left": days,
        "label": DECISION_LABEL.get(run["decision"], run["decision"]),
        "dclass": DECISION_CLASS.get(run["decision"], "b-neutral"),
        "elig_label": ELIG_LABEL.get(run.get("eligibility") or "", ""),
        "elig_class": ELIG_CLASS.get(run.get("eligibility") or "", "b-neutral"),
        "ddday": dday,
        "portal": posting.get("portal", ""),
        "host": posting.get("host", ""),
        "organizer": posting.get("organizer", ""),
        "url": posting.get("url", ""),
        "contact": posting.get("contact", ""),
        "apply_end": posting.get("apply_end", ""),
        "apply_end_time": posting.get("apply_end_time", ""),
        "event_at": (event.get("at") or "")[11:16],
        "event_source": event.get("source", ""),
        "simulated": run.get("simulated") or event.get("simulated", False),
        "profile_label": (load_profiles().get(run.get("profile_id") or "", {}) or {}).get("label", ""),
        "policy_decision": run.get("policy_decision", ""),
        "agent_decision": run.get("agent_decision", ""),
        "dup_note": "추가 지시" if run.get("parent_event") else ("다른 포털" if posting.get("mirror_of") else ""),
        "artifacts": artifacts,
        "pending_email": pending,
        "gates": [{**g, "glabel": GATE_LABEL.get(g["status"], g["status"])} for g in run.get("gates", [])],
        "quote_ok": sum(1 for c in run.get("citations", []) if c.get("verified")),
        "quote_all": len(run.get("citations", [])),
    }


def _filters() -> dict:
    args = request.args
    decision = args.get("decision", args.get("f"))
    sort = args.get("sort")
    raw = args.get("due", "")
    due = int(raw) if re.fullmatch(r"[0-9]{1,3}", raw) else None
    values = {
        "decision": decision if decision in DECISION_LABEL else None,
        "q": args.get("q", "").strip(),
        "due": due if due is not None and due <= 365 else None,
        "sort": sort if sort in ("due", "decision", "title") else None,
    }
    return {k: v for k, v in values.items() if v is not None and v != ""}


def _due_key(run):
    days = run.get("days_left")
    return days if type(days) is int and days >= 0 else float("inf")


def filter_runs(runs, decision="", q="", due=None, sort=""):
    needle = q.casefold()
    rows = [
        r for r in runs
        if (not decision or r["decision"] == decision)
        and (due is None or _due_key(r) <= due)
        and any(needle in (r.get(field) or "").casefold()
                for field in ("posting_title", "host", "organizer"))
    ]
    # load_runs supplies the default order, retained for ties.
    if sort == "due":
        rows.sort(key=_due_key)
    elif sort == "decision":
        rank = {key: i for i, key in enumerate(DECISION_LABEL)}
        rows.sort(key=lambda r: rank.get(r["decision"], len(rank)))
    elif sort == "title":
        rows.sort(key=lambda r: r.get("posting_title") or r.get("headline") or "")
    return rows


def _csv_cell(value):
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        text = "'" + text
    text = re.sub(r"\r\n?|\n", " ", text)
    return text[:299] + "…" if len(text) > 300 else text


@app.get("/export.csv")
def export_csv():
    postings, events = load_postings(), load_events()
    runs = (view(r, postings, events) for r in load_runs())
    output = io.StringIO(newline="")
    output.write("\ufeff")
    writer = csv.writer(output)
    writer.writerow(["run_id", "판단", "자격", "공고명", "주최", "주관", "마감",
                     "남은일수", "다음행동", "승인상태", "이유"])
    for row in filter_runs(runs, **_filters()):
        change = row.get("change") or {}
        deadline = change.get("to") if change.get("field") == "apply_end" else row["apply_end"]
        writer.writerow(map(_csv_cell, [
            row["run_id"], row["label"], row["elig_label"],
            row.get("posting_title") or row.get("headline"), row["host"], row["organizer"],
            deadline, row["days_left"], row.get("next_action") or row.get("headline"),
            row.get("approval", {}).get("status"), row.get("reason"),
        ]))
    filename = datetime.now().astimezone().strftime("nunchi-runs-%Y%m%d-%H%M.csv")
    return Response(output.getvalue(), content_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Content-Type-Options": "nosniff",
    })


def _export_row(row: dict) -> dict:
    change = row.get("change") or {}
    deadline = change.get("to") if change.get("field") == "apply_end" else row["apply_end"]
    return {
        "run_id": row["run_id"],
        "decision": row["decision"],
        "decision_label": row["label"],
        "eligibility": row.get("eligibility"),
        "eligibility_label": row["elig_label"],
        "posting_id": row.get("posting_id"),
        "posting_title": row.get("posting_title") or row.get("headline"),
        "host": row.get("host") or "",
        "organizer": row.get("organizer") or "",
        "portal": row.get("portal") or "",
        "url": row.get("url") or "",
        "deadline": deadline,
        "days_left": row.get("days_left"),
        "next_action": row.get("next_action") or row.get("headline"),
        "approval_status": (row.get("approval") or {}).get("status"),
        "profile_id": row.get("profile_id"),
        "quotes_verified": row.get("quote_ok", 0),
        "quotes_total": row.get("quote_all", 0),
        "llm_calls": row.get("llm_calls") or 0,
        "reason": row.get("reason") or "",
    }


@app.get("/export.json")
def export_json():
    postings, events = load_postings(), load_events()
    all_rows = [view(r, postings, events) for r in load_runs()]
    filters = _filters()
    rows = [_export_row(row) for row in filter_runs(all_rows, **filters)]
    now = datetime.now().astimezone()
    payload = {
        "exported_at": now.isoformat(timespec="seconds"),
        "count": len(rows),
        "total": len(all_rows),
        "filters": filters,
        "runs": rows,
    }
    filename = now.strftime("nunchi-runs-%Y%m%d-%H%M.json")
    return Response(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    content_type="application/json; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Content-Type-Options": "nosniff",
    })


def dashboard(selected: str | None = None):
    events = load_events()
    postings = load_postings()
    profiles = load_profiles()
    runs = [view(r, postings, events) for r in load_runs()]

    stats = {
        "total": len(runs),
        "act": sum(1 for r in runs if r["decision"] == "act"),
        "watch": sum(1 for r in runs if r["decision"] == "watch"),
        "hold": sum(1 for r in runs if r["decision"] == "hold"),
        "silent": sum(1 for r in runs if r["decision"] == "silent"),
        "silent_free": sum(1 for r in runs if r["decision"] == "silent" and not r.get("llm_calls")),
        "act_cost": sum(int(r.get("llm_calls") or 0) for r in runs if r["decision"] == "act"),
        "pending": sum(1 for r in runs if r["approval"].get("status") == "pending"),
        "calls": sum(int(r.get("llm_calls") or 0) for r in runs),
    }
    filters = _filters()
    runs = filter_runs(runs, **filters)
    if selected:
        current = next((r for r in runs if r["run_id"] == selected), None)
        if current is None:
            abort(404)
    else:
        current = next((r for r in runs if r["decision"] == "act"), runs[0] if runs else None)
    profile = profiles.get((current or {}).get("profile_id"), next(iter(profiles.values()), {}))
    today = datetime.now().astimezone()
    weekday = "월화수목금토일"[today.weekday()]
    return render_template(
        "index.html",
        runs=runs,
        current=current,
        stats=stats,
        profile=profile,
        profiles=profiles,
        today=f"{today.year}년 {today.month}월 {today.day}일 {weekday}요일",
        labels=DECISION_LABEL,
        filters=filters,
    )


def _clean_body(text: str) -> str:
    """도구 결과의 repr 껍데기(content=..., name=..., id=...)를 벗겨 읽기 좋게 만든다."""
    text = re.sub(r"^content=", "", text)
    text = re.sub(r"\s*name='[^']*'\s*id='[^']*'\s*tool_call_id='[^']*'$", "", text)
    text = re.sub(r"\s*name='[^']*'\s*id='[^']*'$", "", text)
    if len(text) > 2 and text[0] in "\"'" and text[-1] == text[0]:
        text = text[1:-1]
    text = text.replace("\\n", "\n")
    return text[:600]


@app.get("/")
def index():
    return dashboard(request.args.get("run"))


@app.get("/d/<run_key>")
def decision(run_key: str):
    return dashboard(run_key)


def _md(value: str | None) -> str:
    text = " ".join((value or "").split()) or "—"
    return re.sub(r"([\\|`*_{}\[\]~#])", r"\\\1", html.escape(text, quote=False))


def _stored_run(run_key: str) -> dict:
    run = next((r for r in load_runs() if r["run_id"] == run_key), None)
    if run is None:
        abort(404)
    return run


@app.get("/d/<run_key>/report.md")
def report(run_key: str):
    run = _stored_run(run_key)
    row = view(run, load_postings(), load_events())
    change = row.get("change", {})
    deadline = change["to"] if change.get("field") == "apply_end" else row["apply_end"]
    lines = [
        f"# {_md(row['posting_title'] or row.get('headline'))}", "",
        f"- 주최: {_md(row['host'])}",
        f"- 주관: {_md(row['organizer'])}",
        f"- 마감: {_md(deadline + ' ' + row['apply_end_time'])}",
        f"- 판단: {_md(row['label'])}",
        f"- 자격: {_md(row['elig_label'])}",
        f"- 이유: {_md(row.get('reason'))}", "",
        "## 관문", "", "| 관문 | 결과 | 상세 | 근거 |", "| --- | --- | --- | --- |",
    ]
    for gate in row["gates"]:
        cells = [_md(gate.get(k)) for k in ("label", "glabel", "detail", "evidence")]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "## 자격 요건", ""])
    for req in row.get("requirements", []):
        lines.append(f"- {_md(req.get('question'))} ({_md(req.get('satisfied'))})"
                     f" · “{_md(req.get('quote'))}”")
    if not row.get("requirements"):
        lines.append("없음")
    lines.extend(["", "## 인용", ""])
    for cite in row.get("citations", []):
        status = "검증됨" if cite.get("verified") else "미확인"
        lines.append(f"- “{_md(cite.get('quote'))}” ({status})")
    if not row.get("citations"):
        lines.append("없음")
    lines.extend(["", "## 다음 행동", "",
                  f"- {_md(row.get('next_action') or row.get('headline'))}",
                  f"- 승인 상태: {_md(row['approval'].get('status'))}"])
    return Response("\n".join(lines) + "\n", content_type="text/markdown; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="nunchi-{run_key}.md"',
        "X-Content-Type-Options": "nosniff",
    })


# ------------------------------------------------------------------ 캘린더(.ics)
def _ics_escape(value) -> str:
    """RFC 5545 TEXT escaping: backslash, semicolon, comma and line breaks."""
    text = "" if value is None else str(value)
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n"))


def _ics_fold(line: str) -> str:
    """Fold a content line at 75 octets without splitting a UTF-8 character."""
    out, current, size, limit = [], "", 0, 75
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > limit:
            out.append(current)
            current, size, limit = " ", 1, 74
        current += ch
        size += width
    out.append(current)
    return "\r\n".join(out)


def _deadline_value(row: dict) -> str:
    """The effective deadline: a detected extension wins over the notice snapshot."""
    change = row.get("change") or {}
    if change.get("field") == "apply_end" and change.get("to"):
        return str(change["to"])
    return str(row.get("apply_end") or "")


def _deadline_date(row: dict) -> date | None:
    raw = _deadline_value(row)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _ics_eligible(row: dict) -> bool:
    """Calendar entries are deadlines that still ask for action."""
    if row.get("decision") == "silent":
        return False
    days = row.get("days_left")
    if type(days) is int and days < 0:
        return False
    return _deadline_date(row) is not None


def _ics_event(row: dict, stamp: str) -> list[str]:
    day = _deadline_date(row)
    if day is None:
        return []
    title = row.get("posting_title") or row.get("headline") or row["run_id"]
    deadline = day.isoformat() + (f" {row['apply_end_time']}" if row.get("apply_end_time") else "")
    details = [
        f"판단: {row.get('label') or row.get('decision')}",
        f"자격: {row.get('elig_label') or '—'}",
        f"마감: {deadline}",
    ]
    if row.get("host"):
        details.append(f"주최: {row['host']}")
    if row.get("reason"):
        details.append(f"이유: {row['reason']}")
    details.append(f"다음 행동: {row.get('next_action') or row.get('headline') or '—'}")
    url = re.sub(r"[\r\n]", "", str(row.get("url") or "")).strip()
    if url:
        details.append(f"공고: {url}")
    summary = f"[눈치] {title} 마감"
    lines = [
        "BEGIN:VEVENT",
        f"UID:{row['run_id']}@nunchi-agent",
        f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
        f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{_ics_escape(summary)}",
        f"DESCRIPTION:{_ics_escape(chr(10).join(details))}",
    ]
    if url:
        lines.append(f"URL:{url}")
    lines.extend([
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        "TRIGGER:-P1D",
        f"DESCRIPTION:{_ics_escape(summary)}",
        "END:VALARM",
        "END:VEVENT",
    ])
    return lines


def build_calendar(rows: list[dict], stamp: str | None = None) -> str:
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//nunchi-agent//deadlines//KO",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:눈치 마감 일정",
    ]
    for row in rows:
        lines.extend(_ics_event(row, stamp))
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"


def _ics_response(rows: list[dict], filename: str) -> Response:
    return Response(build_calendar(rows), content_type="text/calendar; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Content-Type-Options": "nosniff",
    })


@app.get("/export.ics")
def export_ics():
    postings, events = load_postings(), load_events()
    rows = [view(r, postings, events) for r in load_runs()]
    chosen = [row for row in filter_runs(rows, **_filters()) if _ics_eligible(row)]
    filename = datetime.now().astimezone().strftime("nunchi-deadlines-%Y%m%d-%H%M.ics")
    return _ics_response(chosen, filename)


@app.get("/d/<run_key>/calendar.ics")
def calendar_ics(run_key: str):
    run = _stored_run(run_key)
    row = view(run, load_postings(), load_events())
    if _deadline_date(row) is None:
        abort(404)
    return _ics_response([row], f"nunchi-{run_key}.ics")


@app.get("/trace/<run_key>")
def trace(run_key: str):
    run = _stored_run(run_key)
    path = ROOT / "data" / "traces" / f"{run_key}.jsonl"
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            body = row.get("input") or row.get("output") or row.get("text") or row.get("error") or ""
            if row.get("messages"):
                body = f"메시지 {row['messages']}개"
            if row.get("requirements"):
                body = f"요건 {row['requirements']}개"
            body = _clean_body(str(body))
            tools = row.get("tools") or []
            if row.get("kind") == "model_reply" and not body and tools:
                body = "도구 호출: " + ", ".join(tools)
            if row.get("kind") == "model_reply" and not body and not tools:
                continue
            rows.append({**row, "body": body})
    return render_template("trace.html", rows=rows, run=run, run_key=run_key)


@app.get("/posting/<posting_id>")
def posting(posting_id: str):
    posting_row = load_postings().get(posting_id)
    if not posting_row:
        abort(404)
    return render_template("posting.html", posting=posting_row)


@app.post("/api/decide")
def api_decide():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(ok=False, error="JSON 객체 필요"), 400
    run_key = payload.get("run_key", "")
    action = payload.get("action")
    reason = payload.get("reason", "")
    if not isinstance(reason, str) or "\x00" in reason or action not in ("approve", "reject") or not run_key:
        return jsonify({"ok": False, "error": "run_key/action 필요"}), 400
    _stored_run(run_key)
    cmd = [sys.executable, "-m", "nunchi.run", "decide", run_key]
    cmd += ["--approve"] if action == "approve" else ["--reject", "--reason", reason or "보내지 않음"]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=600)
    return jsonify({"ok": proc.returncode == 0, "output": proc.stdout[-2000:], "error": proc.stderr[-800:]})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5057, debug=False)
