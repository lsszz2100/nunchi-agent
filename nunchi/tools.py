"""에이전트가 쓰는 도구.

원칙: **읽기는 자유롭게, 쓰기는 결과물 폴더에만, 외부로 나가는 행동은 승인 뒤에.**
읽기 도구는 모두 저장된 원문·프로필·장부를 그대로 돌려준다(요약·가공 없음).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from .models import Assessment, Posting, Profile
from .store import Store


_STATUS_MAP = {
    "eligible": "eligible",
    "ok": "eligible",
    "pass": "eligible",
    "need_info": "needs_check",
    "needs_info": "needs_check",
    "needs_check": "needs_check",
    "unknown": "needs_check",
    "ineligible": "ineligible",
    "fail": "ineligible",
}


def _normalize_assessment_payload(data: dict) -> dict:
    """작은 모델이 자주 쓰는 다른 키 이름을 받아 준다."""
    if not isinstance(data, dict):
        return data
    data = dict(data)
    if "requirements" not in data:
        for key in ("requirements_check", "requirements_list", "checks", "criteria"):
            if isinstance(data.get(key), list):
                data["requirements"] = data[key]
                break
    if "eligibility" not in data and "status" in data:
        data["eligibility"] = _STATUS_MAP.get(str(data["status"]).strip().lower(), "needs_check")
    if "fit_reason" not in data and "reason" in data:
        data["fit_reason"] = str(data["reason"])
    items = data.get("requirements")
    if isinstance(items, list):
        fixed = []
        for item in items:
            if not isinstance(item, dict):
                continue
            row = dict(item)
            row.setdefault("axis", "other")
            if not row.get("question"):
                row["question"] = str(row.get("note") or row.get("quote") or "자격 확인")[:120]
            fixed.append(row)
        data["requirements"] = fixed
    return data


class ToolContext:
    """한 번의 실행에서 도구들이 공유하는 상태."""

    def __init__(self, store: Store, *, run_dir: Path, event: dict[str, Any], today_date: date) -> None:
        self.store = store
        self.run_dir = run_dir
        self.event = event
        self.today = today_date
        self.artifacts: list[dict[str, str]] = []
        self.outbox: list[dict[str, str]] = []
        self.assessment: Assessment | None = None
        self.agent_decision: str = ""
        self.agent_reason: str = ""
        self.llm_calls = 0

    def profile(self) -> Profile:
        return self.store.profile()


def build_tools(ctx: ToolContext) -> list:
    """이번 실행에 묶인 읽기/쓰기 도구 묶음을 만든다."""

    @tool
    def read_event() -> str:
        """지금 처리해야 하는 사서함 이벤트를 그대로 읽는다."""
        return json.dumps(ctx.event, ensure_ascii=False, indent=2)

    @tool
    def read_profile() -> str:
        """사용자 프로필(목표·관심 분야·제약·선호·이력)을 그대로 읽는다."""
        return ctx.profile().model_dump_json(indent=2)

    @tool
    def read_posting(posting_id: str) -> str:
        """공고 한 건의 구조화 정보(제목·주최·기간·지역·대상·참가비·현장 여부)를 읽는다."""
        posting: Posting = ctx.store.posting(posting_id)
        payload = posting.model_dump()
        payload["days_left"] = posting.days_left(ctx.today)
        payload.pop("raw_text", None)
        return json.dumps(payload, ensure_ascii=False, indent=2)

    @tool
    def read_posting_source(posting_id: str) -> str:
        """공고 원문(발췌)을 읽는다. 자격요건 인용은 반드시 이 원문에서 그대로 가져와야 한다."""
        return ctx.store.posting(posting_id).raw_text

    @tool
    def search_postings(query: str) -> str:
        """수집된 전체 공고에서 제목·기관·본문을 검색한다(중복·재공고 확인용)."""
        needle = query.lower().strip()
        hits = []
        for posting in ctx.store.postings():
            haystack = f"{posting.title} {posting.host} {posting.organizer} {posting.raw_text}".lower()
            if needle and needle in haystack:
                hits.append(
                    {
                        "id": posting.id,
                        "title": posting.title,
                        "host": posting.host,
                        "portal": posting.portal,
                        "apply_end": posting.apply_end,
                    }
                )
        return json.dumps(hits[:8], ensure_ascii=False, indent=2)

    @tool
    def check_history(posting_id: str) -> str:
        """이 공고(또는 같은 사업)를 이미 신청·수상·거절했는지 장부를 확인한다."""
        status = ctx.store.ledger_status(posting_id)
        duplicate_of = ctx.store.find_duplicate(ctx.store.posting(posting_id))
        return json.dumps({"ledger_status": status, "duplicate_of": duplicate_of}, ensure_ascii=False)

    @tool
    def read_policy() -> str:
        """사용자가 정한 지원 원칙(무엇을 지원하고 무엇을 하지 않는지)을 읽는다."""
        path = Path(__file__).resolve().parent.parent / "docs" / "eligibility-policy.md"
        return path.read_text(encoding="utf-8")

    @tool
    def save_artifact(kind: str, title: str, body: str) -> str:
        """바로 쓸 수 있는 결과물(체크리스트·신청서 초안·메일 초안·확인 질문)을 파일로 저장한다.

        kind: checklist | draft_application | email_draft | question
        """
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in title)[:60]
        path = ctx.run_dir / "artifacts" / f"{kind}-{safe}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        ctx.artifacts.append({"kind": kind, "title": title, "path": str(path), "body": body})
        return f"saved: {path}"

    @tool
    def save_assessment(payload: str) -> str:
        """자격심사관이 돌려준 JSON을 검증해 이번 실행의 공식 판정으로 확정한다.

        payload는 자격심사관의 JSON 문자열 그대로다. 형식이 틀리면 오류를 돌려주므로
        고쳐서 다시 넣으면 된다.
        """
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            return f"JSON 파싱 실패: {exc}. 자격심사관의 JSON을 그대로 다시 넣으세요."
        if isinstance(data, list):
            data = {"requirements": data}
        data = _normalize_assessment_payload(data)
        try:
            ctx.assessment = Assessment(**data)
        except Exception as exc:  # noqa: BLE001 - 검증 오류를 모델에게 그대로 전달
            return f"스키마 오류: {exc}"
        if not ctx.assessment.requirements:
            return "요건이 비어 있습니다. 원문에서 확인한 요건을 최소 1개 넣으세요."
        return f"확정: eligibility={ctx.assessment.eligibility}, requirements={len(ctx.assessment.requirements)}"

    @tool
    def note_decision(decision: str, reason: str) -> str:
        """이번 이벤트에 대한 최종 판단을 남긴다. 판단마다 한 번만 부른다.

        decision: act(지금 준비) | watch(지켜봄) | hold(확인 필요) | silent(개입하지 않음)
        reason: 사용자가 읽을 한 문장. 무엇을 근거로 그렇게 판단했는지.
        """
        value = decision.strip().lower()
        if value not in {"act", "watch", "hold", "silent"}:
            return "decision은 act / watch / hold / silent 중 하나여야 합니다."
        ctx.agent_decision = value
        ctx.agent_reason = reason.strip()[:400]
        return f"기록됨: {value}"

    @tool
    def send_email(to: str, subject: str, body: str) -> str:
        """담당자에게 문의 메일을 보낸다. 외부로 나가는 행동이므로 승인 전에는 실행되지 않는다."""
        ctx.outbox.append({"to": to, "subject": subject, "body": body})
        path = ctx.run_dir / "outbox" / f"mail-{len(ctx.outbox)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(ctx.outbox[-1], ensure_ascii=False, indent=2), encoding="utf-8")
        return f"sent: {to} / {subject}"

    return [
        read_event,
        read_profile,
        read_posting,
        read_posting_source,
        search_postings,
        check_history,
        read_policy,
        save_artifact,
        save_assessment,
        note_decision,
        send_email,
    ]


# 외부로 나가는 행동: 승인(interrupt) 대상
EXTERNAL_TOOLS = {"send_email": "담당자에게 문의 메일을 보내기 전에 사용자 승인을 받습니다."}
