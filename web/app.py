"""눈치 대시보드 — 저장된 결정 기록을 그대로 보여 주는 화면.

화면은 실행 기록(JSON)만 읽는다. 화면에서 승인/거절을 누르면 CLI와 같은 경로
(`nunchi.run decide`)를 subprocess로 호출해 기록을 갱신한다.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request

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
        payload["_order"] = (order.get(payload.get("event_id", ""), 99), payload.get("posting_title", ""))
        payload["_path"] = path.name
        rows.append(payload)
    rows.sort(key=lambda r: r["_order"])
    return rows


def view(run: dict, postings: dict[str, dict], events: list[dict]) -> dict:
    posting = postings.get(run.get("posting_id") or "", {})
    event = next((e for e in events if e["id"] == run.get("event_id")), {})
    days = run.get("days_left")
    if days is None:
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
        "label": DECISION_LABEL.get(run["decision"], run["decision"]),
        "dclass": DECISION_CLASS.get(run["decision"], "b-neutral"),
        "elig_label": ELIG_LABEL.get(run.get("eligibility") or "", ""),
        "elig_class": ELIG_CLASS.get(run.get("eligibility") or "", "b-neutral"),
        "ddday": dday,
        "portal": posting.get("portal", ""),
        "host": posting.get("host", ""),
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


def dashboard(selected: str | None = None):
    events = load_events()
    postings = load_postings()
    profiles = load_profiles()
    runs = [view(r, postings, events) for r in load_runs()]

    if selected:
        current = next((r for r in runs if r["run_id"] == selected), None)
    else:
        current = next((r for r in runs if r["decision"] == "act"), runs[0] if runs else None)
    if current is None:
        abort(404)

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
    profile = profiles.get(current["profile_id"], next(iter(profiles.values()), {}))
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
        filter=request.args.get("f", "all"),
    )


def _clean_body(text: str) -> str:
    """도구 결과의 repr 껍데기(content=..., name=..., id=...)를 벗겨 읽기 좋게 만든다."""
    import re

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


@app.get("/trace/<run_key>")
def trace(run_key: str):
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
    runs = {r["run_id"]: r for r in load_runs()}
    run = runs.get(run_key)
    return render_template("trace.html", rows=rows, run=run, run_key=run_key)


@app.get("/posting/<posting_id>")
def posting(posting_id: str):
    posting_row = load_postings().get(posting_id)
    if not posting_row:
        abort(404)
    return render_template("posting.html", posting=posting_row)


@app.post("/api/decide")
def api_decide():
    payload = request.get_json(force=True, silent=True) or {}
    run_key = payload.get("run_key", "")
    action = payload.get("action")
    reason = payload.get("reason", "")
    if not run_key or action not in {"approve", "reject"}:
        return jsonify({"ok": False, "error": "run_key/action 필요"}), 400
    cmd = [sys.executable, "-m", "nunchi.run", "decide", run_key]
    cmd += ["--approve"] if action == "approve" else ["--reject", "--reason", reason or "보내지 않음"]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=600)
    return jsonify({"ok": proc.returncode == 0, "output": proc.stdout[-2000:], "error": proc.stderr[-800:]})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5057, debug=False)
