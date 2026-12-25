"""이벤트 실행기 — 사서함 이벤트 하나를 결정 기록 하나로 바꾼다.

사용법
    python -m nunchi.run batch                    # 배치 전체 재생
    python -m nunchi.run event ev-001             # 이벤트 하나
    python -m nunchi.run decide ev-008 --reject --reason "보내지 마"
    python -m nunchi.run decide ev-008 --approve
    python -m nunchi.run replay                   # 저장된 기록 확인
    python -m nunchi.run eval                     # 정답셋 대조(LLM 0회)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler

from .models import Decision, Event, Gate
from .rules import (PolicyInput, blocking_reason, decide, fit_score, prefilter, quotes_grounded, reconcile,
                    verify_requirements)
from .store import Store, today
from .tools import ToolContext

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "data" / "runs"
TRACES = ROOT / "data" / "traces"


def _content_text(response: Any) -> str:
    """모델 응답에서 사람이 읽을 텍스트만 뽑는다(블록 형식 대응)."""
    try:
        content = response.generations[0][0].message.content
    except Exception:  # pragma: no cover - 방어적
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return str(content)


def _unpack_result(result: Any) -> tuple[dict[str, Any], bool, Any]:
    """LangGraph 결과(GraphOutput 또는 dict)에서 상태·인터럽트 여부·인터럽트 값을 꺼낸다."""
    state: dict[str, Any] = {}
    interrupts: Any = None
    if hasattr(result, "value") and isinstance(getattr(result, "value", None), dict):
        state = result.value
        interrupts = getattr(result, "interrupts", None)
    elif isinstance(result, dict):
        state = result
        interrupts = result.get("__interrupt__")
    if interrupts is None and isinstance(state, dict):
        interrupts = state.get("__interrupt__")
    return state, bool(interrupts), interrupts


def _content_text_from_message(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [str(b.get("text", "")) if isinstance(b, dict) else str(b) for b in content]
        return "\n".join(p for p in parts if p)
    return str(content or "")


class TraceRecorder(BaseCallbackHandler):
    """LangChain 콜백을 그대로 JSONL로 남긴다. 화면의 '실행 기록'이 이 파일을 읽는다."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")
        self.steps = 0
        self.model_calls = 0

    def _write(self, kind: str, payload: dict[str, Any]) -> None:
        self.steps += 1
        row = {"n": self.steps, "at": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, **payload}
        with self.path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(row, ensure_ascii=False) + "\n")

    # tools
    def on_tool_start(self, serialized, input_str, **kwargs):  # noqa: ANN001
        self._write("tool_call", {"name": serialized.get("name", "?"), "input": str(input_str)[:600]})

    def on_tool_end(self, output, **kwargs):  # noqa: ANN001
        self._write("tool_result", {"output": str(output)[:600]})

    def on_tool_error(self, error, **kwargs):  # noqa: ANN001
        self._write("tool_error", {"error": str(error)[:400]})

    # model
    def on_chat_model_start(self, serialized, messages, **kwargs):  # noqa: ANN001
        self.model_calls += 1
        self._write("model_call", {"messages": len(messages[0]) if messages else 0})

    def on_llm_end(self, response, **kwargs):  # noqa: ANN001
        calls = []
        try:
            calls = [c.get("name", "?") for c in (response.generations[0][0].message.tool_calls or [])]
        except Exception:  # pragma: no cover - 방어적
            calls = []
        self._write("model_reply", {"text": _content_text(response)[:600], "tools": calls})

    def on_chain_start(self, serialized, inputs, **kwargs):  # noqa: ANN001
        name = (serialized or {}).get("name", "")
        if name in {"LangGraph", "task", "eligibility_auditor", "application_preparer"}:
            self._write("subagent_start", {"name": name})

    def on_chain_end(self, outputs, **kwargs):  # noqa: ANN001
        pass


@dataclass
class RunResult:
    decision: Decision
    interrupted: bool = False
    interrupt_value: Any = None


def _event_message(event: Event, posting_title: str, profile_label: str, tday, target_id: str | None = None) -> str:
    lines = [
        "[사서함 이벤트]",
        f"이벤트: {event.id} ({event.type})",
        f"수신: {event.at.isoformat()} · 출처: {event.source}",
        f"오늘: {tday.isoformat()}",
        f"프로필: {profile_label}",
    ]
    if target_id:
        lines.append(f"공고: {target_id} — {posting_title}")
        lines.append("이번에는 이 공고 한 건만 처리합니다. 다른 공고는 다음 차례에 처리하므로 건드리지 않습니다.")
    if event.type == "posting_revised":
        lines.append("이 공고는 이전에 알린 뒤 원문이 수정되었습니다. 무엇이 달라졌는지 확인하세요.")
    if event.type == "profile_updated":
        lines.append(f"프로필이 '{profile_label}'로 바뀌었습니다. 이 공고를 새 프로필로 다시 판정하세요.")
    lines.append("")
    lines.append("지시: 정해진 순서대로 확인하고, 개입할 이유가 없으면 'silent'로 끝내세요.")
    lines.append("판단이 끝나면 반드시 save_assessment로 자격 심사 결과를 확정하세요.")
    return "\n".join(lines)


def _collect_artifacts(ctx: ToolContext) -> list[dict[str, str]]:
    rows = []
    for item in ctx.artifacts:
        rows.append(
            {
                "kind": item["kind"],
                "title": item["title"],
                "body": item["body"][:4000],
                "path": str(Path(item["path"]).relative_to(ROOT)) if str(item["path"]).startswith(str(ROOT)) else item["path"],
            }
        )
    return rows


def _is_quota_error(exc: BaseException) -> bool:
    text = str(exc)
    return "RESOURCE_EXHAUSTED" in text or "429" in text


def _quota_model(exc: BaseException) -> str | None:
    """429 메시지에서 어느 모델이 한도를 넘었는지 뽑는다."""
    import re

    match = re.search(r"model '([^']+)'", str(exc))
    return match.group(1) if match else None


def process_event(
    store: Store,
    event: Event,
    *,
    model: Any | None = None,
    judge: Any | None = None,
    checkpointer: Any | None = None,
    resume: dict[str, Any] | None = None,
    followup: str | None = None,
    thread_suffix: str = "",
    posting_id: str | None = None,
) -> RunResult:
    """이벤트 하나를 처리한다. resume이 있으면 멈춰 있던 그래프를 이어서 실행한다."""
    tday = today()
    target_posting = posting_id or event.posting_id
    posting = store.posting(target_posting) if target_posting else None
    profile = store.profile(event.profile_id if event.type == "profile_updated" and not resume else None)

    run_key = f"{event.id}{thread_suffix}" + (f"-{target_posting}" if posting_id and posting_id != event.posting_id else "")
    run_dir = RUNS / run_key
    run_dir.mkdir(parents=True, exist_ok=True)
    trace = TraceRecorder(TRACES / f"{run_key}.jsonl")

    ctx = ToolContext(store, run_dir=run_dir, event=event.model_dump(mode="json"), today_date=tday)
    base = {
        "run_id": run_key,
        "event_id": event.id,
        "posting_id": target_posting,
        "posting_title": posting.title if posting else "",
        "profile_id": profile.profile_id,
        "simulated": event.simulated,
    }

    # 1) 규칙 관문 (LLM 없이)
    gates: list[Gate] = []
    if posting:
        gates = prefilter(
            posting,
            profile,
            today_date=tday,
            duplicate_of=store.find_duplicate(posting),
            ledger_status=store.ledger_status(posting.id),
        )

    blocked = blocking_reason(gates)
    if blocked and not resume:
        decision = Decision(
            **base,
            decision="silent",
            eligibility="ineligible" if blocked[0] in {"deadline", "fee", "onsite"} else None,
            headline="개입하지 않음",
            reason=blocked[1],
            gates=gates,
            days_left=posting.days_left(tday) if posting else None,
        )
        _persist(store, decision, run_key)
        return RunResult(decision)

    # 2) Deep Agents 실행
    from .agent import build_agent

    started = time.time()
    agent = build_agent(ctx, model=model, judge=judge, checkpointer=checkpointer)
    decision_model = getattr(model, "model", model.__class__.__name__) if model is not None else "default"
    config = {"configurable": {"thread_id": run_key}, "callbacks": [trace], "recursion_limit": 40}

    agent_input: Any
    if resume is not None:
        from langgraph.types import Command

        agent_input = Command(resume=resume)
    elif followup is not None:
        agent_input = {"messages": [{"role": "user", "content": f"[사용자] {followup}"}]}
    else:
        agent_input = {
            "messages": [{"role": "user", "content": _event_message(event, posting.title if posting else "", profile.label, tday, target_posting)}]
        }

    result = agent.invoke(agent_input, config, version="v2")
    state, interrupted, interrupt_value = _unpack_result(result)

    # 3) 사후 검증 + 정책
    ctx_warnings: list[str] = list(getattr(ctx, "warnings", []))
    assessment = ctx.assessment
    if assessment is None and posting and not interrupted and model is not None and resume is None:
        from .audit import direct_audit

        assessment = direct_audit(judge or model, posting, profile)
        if assessment is not None:
            ctx_warnings.append("에이전트가 save_assessment를 호출하지 않아 심사관에게 한 번 더 물어 판정함(폴백)")
            trace._write("fallback_audit", {"requirements": len(assessment.requirements)})
    citations = []
    requirements = []
    if assessment:
        requirements, warnings = verify_requirements(assessment.requirements, posting.raw_text if posting else "")
        raw = posting.raw_text if posting else ""
        citations = [
            {"quote": r.quote, "verified": quotes_grounded(r.quote, raw), "note": r.note} for r in requirements
        ]
        assessment = assessment.model_copy(update={"requirements": requirements})
        if warnings:
            assessment = assessment.model_copy(
                update={
                    "eligibility": "needs_check" if assessment.eligibility == "eligible" else assessment.eligibility,
                }
            )
            ctx_warnings.extend(warnings)
        assessment, reconcile_warnings = reconcile(assessment)
        ctx_warnings.extend(reconcile_warnings)

    fit = fit_score(posting, profile)[0] if posting else 0
    if posting:
        decision_name, reason = decide(
            PolicyInput(
                posting=posting,
                profile=profile,
                gates=gates,
                assessment=assessment,
                days_left=posting.days_left(tday),
            )
        )
    else:
        decision_name, reason = "silent", "대상 공고 없음"

    change: dict[str, str] = {}
    force_act = False
    if event.type == "posting_revised" and posting:
        base_posting = store.base_posting(posting.id)
        if base_posting is not None and base_posting.apply_end != posting.apply_end:
            change = {"field": "apply_end", "from": base_posting.apply_end, "to": posting.apply_end}
            decision_name = "act"
            reason = f"마감 변경 감지: {base_posting.apply_end} → {posting.apply_end}"
            force_act = True

    policy_decision = decision_name
    if interrupted:
        decision_name = "hold"
        reason = "외부 발송 전 승인 대기"
    elif ctx.agent_decision:
        agent_decision = ctx.agent_decision
        if ctx.agent_reason:
            reason = ctx.agent_reason
        if force_act:
            decision_name = "act"
        elif agent_decision == "act" and (assessment is None or assessment.eligibility != "eligible"):
            decision_name = "hold"
            reason = f"자격을 확정하지 못해 준비로 넘기지 않음: {reason}"
        else:
            decision_name = agent_decision

    headline_map = {
        "act": "지금 준비하면 됩니다",
        "watch": "지켜보는 중",
        "hold": "확인 필요",
        "silent": "개입하지 않음",
    }
    approval = {"required": interrupted, "tool": "send_email" if interrupted else "", "status": "pending" if interrupted else "none"}

    artifacts = _collect_artifacts(ctx)
    if decision_name == "hold" and not any(a["kind"] == "question" for a in artifacts):
        ctx_question = assessment.open_questions[0] if assessment and assessment.open_questions else reason
        body = f"# 확인이 필요한 한 가지\n\n{ctx_question}\n\n답에 따라: 예 → 준비 착수 / 아니오 → 이 건은 넘깁니다.\n"
        path = run_dir / "artifacts" / "question-confirm.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        artifacts.append({"kind": "question", "title": "확인 질문", "body": body, "path": str(path.relative_to(ROOT))})

    if decision_name in {"act", "watch"} and posting:
        if not any(a["kind"] == "calendar_block" for a in artifacts):
            start = posting.deadline.fromordinal(posting.deadline.toordinal() - min(3, max(0, (posting.days_left(tday)))))
            body = (
                f"# 달력에 넣을 일정\n\n"
                f"- 제목: [지원] {posting.title}\n"
                f"- 마감: {posting.apply_end} {posting.apply_end_time}\n"
                f"- 준비 시작: {start.isoformat()} (마감 3일 전)\n"
                f"- 접수: {posting.portal} · {posting.url}\n"
                f"- 문의: {posting.contact}\n"
            )
            path = run_dir / "artifacts" / "calendar-block.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
            artifacts.append({"kind": "calendar_block", "title": "달력 초안", "body": body, "path": str(path.relative_to(ROOT))})

    if decision_name == "act" and not any(a["kind"] in {"checklist", "draft_application"} for a in artifacts):
        ctx_warnings.append("결과물 초안이 만들어지지 않았습니다(모델이 save_artifact를 호출하지 않음)")

    agent_note = ""
    try:
        last = state["messages"][-1]
        agent_note = _content_text_from_message(last.content)[:1200]
    except Exception:  # pragma: no cover - 방어적
        agent_note = ""

    decision = Decision(
        **base,
        decision=decision_name,
        policy_decision=policy_decision,
        agent_decision=ctx.agent_decision,
        eligibility=assessment.eligibility if assessment else None,
        headline=headline_map[decision_name],
        reason=reason,
        gates=gates,
        citations=citations,
        requirements=requirements,
        fit_score=fit,
        days_left=posting.days_left(tday) if posting else None,
        artifacts=artifacts,
        approval=approval,
        llm_calls=trace.model_calls,
        model=str(decision_model),
        trace_steps=trace.steps,
        agent_note=agent_note,
        warnings=ctx_warnings,
        change=change,
        elapsed_s=round(time.time() - started, 1),
    )
    _persist(store, decision, run_key)
    return RunResult(decision, interrupted=interrupted, interrupt_value=interrupt_value)


def _persist(store: Store, decision: Decision, run_key: str) -> None:
    payload = decision.model_dump(mode="json")
    path = RUNS / f"{run_key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    store.record_decision({"event_id": run_key, "decision": decision.decision})
    if decision.posting_id:
        store.mark_seen(store.posting(decision.posting_id))


# ------------------------------------------------------------------ CLI
def _load_events(path: Path) -> list[Event]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [Event(**row) for row in payload["events"]]


def _run_one(store: Store, event: Event, model: Any, judge: Any, saver: Any, attempt: int) -> list[RunResult]:
    """이벤트 하나를 유형에 맞게 처리한다(회전 재시도 시 attempt로 스레드를 분리)."""
    suffix = f"-r{attempt}" if attempt else ""
    results: list[RunResult] = []
    if event.type == "profile_updated":
        store.set_profile(event.profile_id or "person")
        for pid in event.recheck_posting_ids:
            results.append(process_event(store, event, model=model, judge=judge, checkpointer=saver, posting_id=pid, thread_suffix=suffix))
    elif event.type == "application_submitted":
        store.add_history(event.posting_id or "", "submitted", "사용자가 직접 제출")
        results.append(process_event(store, event, model=model, judge=judge, checkpointer=saver, thread_suffix=suffix))
    elif event.type == "posting_revised":
        if event.revision_patch:
            store.apply_revision(event.posting_id or "", event.revision_patch)
        results.append(process_event(store, event, model=model, judge=judge, checkpointer=saver, thread_suffix=suffix))
    else:
        results.append(process_event(store, event, model=model, judge=judge, checkpointer=saver, thread_suffix=suffix))
    return results


def cmd_batch(args: argparse.Namespace) -> int:
    from langgraph.checkpoint.sqlite import SqliteSaver

    from .agent import candidate_models

    store = Store()
    if args.fresh:
        store.reset_state()
    events = _load_events(Path(args.events))
    runnable = [e for e in events if not args.only or e.id in args.only]

    models = candidate_models("main")
    judges = candidate_models("judge")
    exhausted: set[str] = set()
    with SqliteSaver.from_conn_string(str(ROOT / "data" / "state" / "checkpoints.sqlite")) as saver:
        for event in runnable:
            for attempt in range(4):
                model = next((m for m in models if getattr(m, "model", "") not in exhausted), None)
                judge = next((m for m in judges if getattr(m, "model", "") not in exhausted), None)
                if args.dry_run:
                    model = None  # 규칙 관문만 확인
                    judge = None
                try:
                    results = _run_one(store, event, model, judge, saver, attempt)
                    for res in results:
                        suffix = f" [{res.decision.posting_id}]" if res.decision.posting_id and res.decision.posting_id != event.posting_id else ""
                        print(f"{res.decision.run_id.split('-r')[0]}{suffix} → {res.decision.decision:6s} | {res.decision.reason[:90]}")
                    break
                except Exception as exc:  # noqa: BLE001 - 한도 오류면 그 모델만 제외하고 재시도
                    hit = _quota_model(exc)
                    if _is_quota_error(exc) and not args.dry_run:
                        if hit:
                            exhausted.add(hit)
                            print(f"   · {hit} 한도 초과 → 제외하고 재시도")
                        else:
                            for m in (model, judge):
                                if m is not None:
                                    exhausted.add(getattr(m, "model", ""))
                            print("   · 한도 초과(모델명 미상) → 현재 모델 제외하고 재시도")
                        if all(getattr(m, "model", "") in exhausted for m in models):
                            print(f"!! {event.id} 실패: 쓸 수 있는 모델이 없습니다")
                            break
                        continue
                    print(f"!! {event.id} 실패: {type(exc).__name__}: {str(exc)[:200]}")
                    break
    return 0


def cmd_event(args: argparse.Namespace) -> int:
    from langgraph.checkpoint.sqlite import SqliteSaver

    store = Store()
    events = {e.id: e for e in _load_events(Path(args.events))}
    event = events[args.event_id]
    with SqliteSaver.from_conn_string(str(ROOT / "data" / "state" / "checkpoints.sqlite")) as saver:
        res = process_event(store, event, checkpointer=saver)
    print(json.dumps(res.decision.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0


def cmd_followup(args: argparse.Namespace) -> int:
    """보류 건에 사용자가 말을 걸면 이어서 일한다.

    메일처럼 외부로 나가는 도구는 interrupt_on에 걸려 있어, 승인 전에는 실행되지 않고
    여기서 멈춘다. 무엇을 누구에게 보내려 했는지가 기록에 남는다.
    """
    from langgraph.checkpoint.sqlite import SqliteSaver

    from .agent import build_agent, candidate_models

    store = Store()
    event = {e.id: e for e in _load_events(Path(args.events))}[args.event_id]
    posting = store.posting(event.posting_id) if event.posting_id else None
    profile = store.profile()
    run_key = f"{event.id}-f1"
    run_dir = RUNS / run_key
    run_dir.mkdir(parents=True, exist_ok=True)
    trace = TraceRecorder(TRACES / f"{run_key}.jsonl")
    ctx = ToolContext(store, run_dir=run_dir, event=event.model_dump(mode="json"), today_date=today())

    context_lines = [
        f"[이어서 지시] {args.ask}",
        "",
        f"대상 공고: {posting.id if posting else '?'} — {posting.title if posting else ''}",
        f"공고 담당자 연락처: {posting.contact if posting else ''}",
        f"공고 원문은 read_posting_source('{posting.id if posting else ''}')로 읽습니다.",
        f"사용자 프로필은 read_profile로 읽습니다. 오늘은 {today().isoformat()}입니다.",
        "지시대로 실행하세요. 외부 발송 도구는 승인 게이트에서 멈춥니다.",
    ]

    models = candidate_models("main")
    judges = candidate_models("judge")
    result = None
    used = None
    with SqliteSaver.from_conn_string(str(ROOT / "data" / "state" / "checkpoints.sqlite")) as saver:
        for attempt in range(min(3, len(models))):
            model = models[attempt]
            judge = judges[min(attempt, len(judges) - 1)]
            agent = build_agent(ctx, model=model, judge=judge, checkpointer=saver)
            config = {"configurable": {"thread_id": run_key}, "callbacks": [trace], "recursion_limit": 30}
            try:
                result = agent.invoke({"messages": [{"role": "user", "content": "\n".join(context_lines)}]}, config, version="v2")
                used = getattr(model, "model", "")
                break
            except Exception as exc:  # noqa: BLE001
                if _is_quota_error(exc):
                    continue
                raise
    if result is None:
        print("!! 실행하지 못했습니다(모델 한도).")
        return 1

    state, interrupted, interrupt_value = _unpack_result(result)
    pending = _interrupt_email(interrupt_value) if interrupted else {}
    artifacts = _collect_artifacts(ctx)
    decision = Decision(
        run_id=run_key,
        event_id=event.id,
        posting_id=event.posting_id,
        posting_title=posting.title if posting else "",
        profile_id=profile.profile_id,
        decision="hold",
        eligibility=None,
        headline="승인 대기" if interrupted else "이어서 처리함",
        reason="외부 발송 전 승인 대기" if interrupted else "발송 도구를 호출하지 않음",
        fit_score=0,
        days_left=posting.days_left(today()) if posting else None,
        artifacts=artifacts,
        approval={"required": interrupted, "tool": "send_email" if interrupted else "", "status": "pending" if interrupted else "none"},
        llm_calls=trace.model_calls,
        model=used or "",
        trace_steps=trace.steps,
        agent_note=_content_text_from_message(state["messages"][-1].content)[:1200] if state.get("messages") else "",
        parent_event=event.id,
    )
    record_path = RUNS / f"{run_key}.json"
    record_path.write_text(json.dumps(decision.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8")
    if interrupted:
        (RUNS / f"{run_key}-pending-email.json").write_text(json.dumps(pending, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{event.id}: 승인 대기 — 받는 사람 {pending.get('to','?')} / 제목 {pending.get('subject','?')}")
        print(f"  승인: python -m nunchi.run decide {run_key} --approve")
        print(f"  거절: python -m nunchi.run decide {run_key} --reject --reason \"...\"")
    else:
        print(f"{event.id}: 승인 없이 끝남(발송 도구 호출 없음) — {decision.reason}")
    return 0


def _interrupt_email(value: Any) -> dict[str, str]:
    """interrupt 값에서 발송하려던 메일 한 건을 꺼낸다."""
    try:
        requests = value[0].value.get("action_requests", []) if isinstance(value, (list, tuple)) else []
        if requests:
            args = requests[0].get("args", {})
            return {"to": str(args.get("to", "")), "subject": str(args.get("subject", "")), "body": str(args.get("body", ""))}
    except Exception:  # noqa: BLE001
        pass
    return {"to": "", "subject": "", "body": ""}


def cmd_decide(args: argparse.Namespace) -> int:
    """승인 대기 건을 승인/거절한다. 승인하면 그때 도구가 실제로 실행된다."""
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.types import Command

    from .agent import build_agent, candidate_models

    store = Store()
    run_key = args.run_key
    event_id = run_key.split("-f")[0]
    event = {e.id: e for e in _load_events(Path(args.events))}[event_id]
    run_dir = RUNS / run_key
    trace = TraceRecorder(TRACES / f"{run_key}.jsonl")
    ctx = ToolContext(store, run_dir=run_dir, event=event.model_dump(mode="json"), today_date=today())

    resume = {"decisions": [{"type": "approve"} if args.approve else {"type": "reject", "message": args.reason or "보내지 않음"}]}
    model = candidate_models("main")[0]
    judge = candidate_models("judge")[0]
    state: dict[str, Any] = {}
    interrupted = False
    resume_failed = ""
    try:
        with SqliteSaver.from_conn_string(str(ROOT / "data" / "state" / "checkpoints.sqlite")) as saver:
            agent = build_agent(ctx, model=model, judge=judge, checkpointer=saver)
            config = {"configurable": {"thread_id": run_key}, "callbacks": [trace], "recursion_limit": 30}
            result = agent.invoke(Command(resume=resume), config, version="v2")
        state, interrupted, interrupt_value = _unpack_result(result)
    except Exception as exc:  # noqa: BLE001 - 모델 한도여도 사용자의 결정은 기록해야 한다
        if not _is_quota_error(exc):
            raise
        resume_failed = "모델 한도로 그래프를 재개하지 못하고 결정만 기록했습니다."
        trace._write("resume_skipped", {"reason": resume_failed})
        print(f"   · {resume_failed}")

    record_path = RUNS / f"{run_key}.json"
    payload = json.loads(record_path.read_text(encoding="utf-8"))
    payload["approval"] = {
        "required": True,
        "tool": "send_email",
        "status": "approved" if args.approve else "rejected",
        "decided_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "reason": "" if args.approve else (args.reason or "보내지 않음"),
    }
    payload["decision"] = "act" if (args.approve and not interrupted) else "silent"
    if resume_failed:
        payload.setdefault("warnings", []).append(resume_failed)
    payload["headline"] = "승인 후 발송 완료" if args.approve else "사용자가 거절함"
    payload["reason"] = (
        "사용자가 승인해 문의 메일을 보냈습니다." if args.approve else f"사용자가 거절: {args.reason or '보내지 않음'}"
    )
    payload["artifacts"] = _collect_artifacts(ctx) or payload.get("artifacts", [])
    if state.get("messages"):
        payload["agent_note"] = _content_text_from_message(state["messages"][-1].content)[:1200]
    record_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.approve:
        store.add_history(event.posting_id or "", "emailed", "문의 메일 발송 승인")
        sent = list((run_dir / "outbox").glob("*.json")) if (run_dir / "outbox").exists() else []
        print(f"{run_key}: 승인 완료 · 발송 기록 {len(sent)}건")
    else:
        store.add_history(event.posting_id or "", "rejected", args.reason or "보내지 않음")
        print(f"{run_key}: 거절 반영(다시 권하지 않음) — {args.reason or '보내지 않음'}")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    rows = []
    for path in sorted(RUNS.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows.append({k: payload.get(k) for k in ("run_id", "decision", "eligibility", "reason", "days_left")})
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    from .evaluate import main as evaluate_main

    forwarded: list[str] = []
    if args.json:
        forwarded.append("--json")
    if args.strict:
        forwarded.append("--strict")
    return evaluate_main(forwarded)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nunchi")
    parser.add_argument("--events", default=str(ROOT / "data" / "events" / "batch-2026-12-11.json"))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_batch = sub.add_parser("batch", help="이벤트 묶음 전체 실행")
    p_batch.add_argument("--fresh", action="store_true", help="장부·수집 이력 초기화")
    p_batch.add_argument("--only", nargs="*", default=None, help="지정한 이벤트만")
    p_batch.add_argument("--dry-run", action="store_true", help="LLM 없이 규칙 관문만 실행")
    p_batch.set_defaults(func=cmd_batch)

    p_event = sub.add_parser("event", help="이벤트 하나 실행")
    p_event.add_argument("event_id")
    p_event.set_defaults(func=cmd_event)

    p_decide = sub.add_parser("decide", help="승인 대기 건 승인/거절")
    p_decide.add_argument("run_key", help="실행 키(예: ev-007-f1)")
    p_decide.add_argument("--approve", action="store_true")
    p_decide.add_argument("--reject", action="store_true")
    p_decide.add_argument("--reason", default="")
    p_decide.set_defaults(func=cmd_decide)

    p_follow = sub.add_parser("followup", help="승인 대기 건에 이어서 말 걸기")
    p_follow.add_argument("event_id")
    p_follow.add_argument("--ask", required=True, help="사용자가 한 말")
    p_follow.set_defaults(func=cmd_followup)

    p_replay = sub.add_parser("replay", help="저장된 결정 기록 요약")
    p_replay.set_defaults(func=cmd_replay)

    p_eval = sub.add_parser("eval", help="정답셋과 저장된 기록 대조(LLM 0회)")
    p_eval.add_argument("--json", action="store_true", help="JSON으로 출력")
    p_eval.add_argument("--strict", action="store_true", help="100%% 미만이면 종료 코드 1")
    p_eval.set_defaults(func=cmd_eval)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
