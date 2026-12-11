"""Nunchi(눈치) 데이터 모델.

공고(Posting), 사용자 프로필(Profile), 이벤트(Event), 그리고 Deep Agents가
돌려주는 자격 심사(Assessment)와 최종 결정(Decision)을 한 곳에서 정의한다.
모든 판정은 이 스키마를 통과한 값만 기록되므로, 실행 기록과 화면이 같은
구조를 공유한다.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

DecisionKind = Literal["act", "watch", "hold", "silent"]
Eligibility = Literal["eligible", "needs_check", "ineligible"]
GateStatus = Literal["pass", "fail", "unknown", "skip"]
Axis = Literal["entity", "region", "age", "experience", "team", "business_age", "cost", "other"]


class Prize(BaseModel):
    cash_krw: int = 0
    note: str = ""


class Posting(BaseModel):
    """공고 한 건. raw_text는 발췌 원문이며 모든 인용의 근거가 된다."""

    id: str
    portal: str
    url: str
    title: str
    host: str
    organizer: str = ""
    category: str = ""
    apply_start: str = ""
    apply_end: str
    apply_end_time: str = "23:59"
    region: list[str] = Field(default_factory=list)
    targets: list[str] = Field(default_factory=list)
    entry_fee_krw: int = 0
    onsite_required: bool = False
    prize: Prize = Field(default_factory=Prize)
    benefit: str = ""
    contact: str = ""
    detail_available: bool = True
    mirror_of: str | None = None
    raw_text: str = ""
    revision: int = 1

    @property
    def deadline(self) -> date:
        return date.fromisoformat(self.apply_end)

    def days_left(self, today: date) -> int:
        return (self.deadline - today).days

    @property
    def cash_prize(self) -> int:
        return self.prize.cash_krw


class Constraints(BaseModel):
    no_fee: bool = True
    online_only: bool = True
    max_prep_days: int = 10
    weekly_hours: int = 8


class Preferences(BaseModel):
    lead_time_days: int = 14
    prioritize_cash_prize: bool = True
    prefer_repeatable_format: bool = True


class Asset(BaseModel):
    kind: str
    name: str
    note: str = ""


class Business(BaseModel):
    entity_name: str
    type: str = ""
    since: str = ""
    employees: int = 0


class HistoryItem(BaseModel):
    posting_id: str
    status: Literal["submitted", "won", "rejected", "skipped"]
    at: datetime | None = None
    note: str = ""


class Profile(BaseModel):
    profile_id: str
    label: str
    summary: str
    name: str
    region: str
    entity: Literal["개인", "사업자", "팀"]
    business: Business | None = None
    age: int | None = None
    interests: list[str] = Field(default_factory=list)
    goals: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)
    assets: list[Asset] = Field(default_factory=list)
    constraints: Constraints = Field(default_factory=Constraints)
    preferences: Preferences = Field(default_factory=Preferences)
    history: list[HistoryItem] = Field(default_factory=list)

    def history_status(self, posting_id: str) -> str | None:
        for item in self.history:
            if item.posting_id == posting_id:
                return item.status
        return None


class Event(BaseModel):
    id: str
    at: datetime
    type: Literal[
        "posting_discovered",
        "posting_revised",
        "profile_updated",
        "application_submitted",
        "digest_tick",
    ]
    posting_id: str | None = None
    profile_id: str | None = None
    source: str = ""
    expectation: str | None = None
    simulated: bool = False
    revision_patch: dict[str, Any] | None = None
    recheck_posting_ids: list[str] = Field(default_factory=list)


class Gate(BaseModel):
    """결정적(규칙) 관문 하나의 결과. LLM 없이 계산된다."""

    id: str
    label: str
    status: GateStatus
    detail: str = ""
    evidence: str = ""


class Requirement(BaseModel):
    """공고 원문에서 뽑아낸 자격요건 하나와 그 근거 인용."""

    axis: Axis = "other"
    question: str = ""
    quote: str = ""
    profile_fact: str = ""
    satisfied: Literal["true", "false", "unknown"] = "unknown"
    note: str = ""

    @field_validator("quote", "note", "question")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class Assessment(BaseModel):
    """Deep Agents 서브에이전트(자격 심사관)가 돌려주는 구조화 결과."""

    eligibility: Eligibility = "needs_check"
    confidence: Literal["high", "medium", "low"] = "medium"
    requirements: list[Requirement] = Field(default_factory=list)
    fit_reason: str = ""
    open_questions: list[str] = Field(default_factory=list)


class Citation(BaseModel):
    quote: str
    verified: bool
    note: str = ""


class Artifact(BaseModel):
    kind: Literal["checklist", "draft_application", "email_draft", "calendar_block", "question"]
    title: str
    body: str
    path: str = ""


class Approval(BaseModel):
    required: bool = False
    tool: str = ""
    status: Literal["none", "pending", "approved", "rejected"] = "none"
    decided_at: datetime | None = None
    reason: str = ""


class Decision(BaseModel):
    run_id: str
    event_id: str
    posting_id: str | None
    posting_title: str = ""
    profile_id: str
    decision: DecisionKind
    policy_decision: str = ""
    agent_decision: str = ""
    eligibility: Eligibility | None = None
    headline: str = ""
    reason: str = ""
    gates: list[Gate] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)
    fit_score: int = 0
    days_left: int | None = None
    artifacts: list[Artifact] = Field(default_factory=list)
    approval: Approval = Field(default_factory=Approval)
    llm_calls: int = 0
    model: str = ""
    trace_steps: int = 0
    agent_note: str = ""
    warnings: list[str] = Field(default_factory=list)
    elapsed_s: float = 0.0
    simulated: bool = False
    change: dict[str, str] = Field(default_factory=dict)
    parent_event: str = ""

    def is_silent(self) -> bool:
        return self.decision == "silent"
