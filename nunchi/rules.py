"""결정적 판단 계층 — 규칙 엔진과 근거 검증.

LLM은 원문을 읽고 해석하지만, **먼저 걸러야 하는 것**과 **인용이 진짜인지**는
여기서 코드로 판정한다. 이 파일의 함수는 LLM 없이도 같은 입력에 같은 답을 낸다.
(실행 기록의 '침묵 사유'와 '근거 검증'은 모두 이 모듈의 결과다.)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from .models import Assessment, Gate, Posting, Profile, Requirement

_PUNCT = re.compile(r"[\s\u00a0·ㆍ.,:;!?\"'“”‘’()\[\]{}<>~\-–—/\\|※☞■◆•*]+")
_NUM = re.compile(r"\d+")


def normalize(text: str) -> str:
    """인용 대조용 정규화: 공백·문장부호·따옴표 차이를 없애고 소문자로 만든다."""
    return _PUNCT.sub("", text).lower()


def quotes_grounded(quote: str, raw_text: str) -> bool:
    """인용문이 원문 안에 실제로 있는지 확인한다(정규화 후 부분 문자열)."""
    if not quote or not raw_text:
        return False
    q, src = normalize(quote), normalize(raw_text)
    if len(q) < 8:
        return False
    if q in src:
        return True
    # 원문이 줄바꿈으로 잘린 발췌일 수 있으므로 앞 40자(정규화 기준)로 한 번 더 본다.
    head = q[:40]
    return len(head) >= 20 and head in src


def reconcile(assessment: Assessment) -> tuple[Assessment, list[str]]:
    """모델이 말한 판정과 요건별 결과가 어긋나면, 근거(요건)를 기준으로 다시 계산한다.

    예: 요건 하나가 false인데 eligibility=needs_check로 왔다면 → ineligible.
    판정은 항상 근거에서 유도되어야 한다.
    """
    warnings: list[str] = []
    if not assessment.requirements:
        return assessment, warnings
    states = [r.satisfied for r in assessment.requirements]
    if "false" in states:
        computed = "ineligible"
    elif "unknown" in states:
        computed = "needs_check"
    else:
        computed = "eligible"
    if computed != assessment.eligibility:
        warnings.append(f"모델 판정({assessment.eligibility})과 요건 결과가 달라 근거 기준({computed})으로 다시 계산")
        assessment = assessment.model_copy(update={"eligibility": computed})
    return assessment, warnings


def verify_requirements(requirements: list[Requirement], raw_text: str) -> tuple[list[Requirement], list[str]]:
    """요건별 인용을 검증하고, 근거가 없거나 코드가 이해할 수 없는 요건을 표시한다.

    반환: (보정된 요건 목록, 사람이 읽을 경고 목록)
    """
    warnings: list[str] = []
    checked: list[Requirement] = []
    for req in requirements:
        grounded = quotes_grounded(req.quote, raw_text)
        note = req.note
        if not grounded:
            note = (note + " / 인용문이 원문에서 확인되지 않아 확정할 수 없음").strip(" /")
            warnings.append(f"{req.axis}: 인용 미확인 — '{req.quote[:40]}…'")
        checked.append(req.model_copy(update={"note": note, "satisfied": req.satisfied if grounded else "unknown"}))
    return checked, warnings


# --------------------------------------------------------------------- 관문
def prefilter(posting: Posting, profile: Profile, *, today_date: date, duplicate_of: str | None,
              ledger_status: str | None) -> list[Gate]:
    """LLM을 부르기 전에 코드로 확정할 수 있는 관문.

    여기서 fail이 나오면 모델 호출 없이 침묵한다(비용·오탐 방지).
    """
    gates: list[Gate] = []

    left = posting.days_left(today_date)
    gates.append(
        Gate(
            id="deadline",
            label="접수 기간",
            status="pass" if left >= 0 else "fail",
            detail=f"마감 {posting.apply_end} {posting.apply_end_time} · {'D-' + str(left) if left >= 0 else '마감 ' + str(-left) + '일 경과'}",
            evidence=f"신청기간 {posting.apply_start} ~ {posting.apply_end}",
        )
    )

    if duplicate_of:
        gates.append(
            Gate(
                id="duplicate",
                label="중복 게시",
                status="fail",
                detail=f"이미 수집한 공고와 같은 사업({duplicate_of})",
                evidence="제목·주최 정규화 키 일치 또는 원문이 같은 공고를 가리킴",
            )
        )
    else:
        gates.append(Gate(id="duplicate", label="중복 게시", status="pass", detail="처음 보는 공고"))

    if ledger_status in {"submitted", "won"}:
        gates.append(
            Gate(
                id="ledger",
                label="처리 이력",
                status="fail",
                detail=f"장부에 '{ledger_status}'로 기록됨",
                evidence="이미 신청·수상한 건은 다시 권하지 않는다",
            )
        )
    elif ledger_status == "rejected":
        gates.append(
            Gate(id="ledger", label="처리 이력", status="skip", detail="이전에 사용자가 거절한 건", evidence="재추천 금지")
        )
    else:
        gates.append(Gate(id="ledger", label="처리 이력", status="pass", detail="처리 이력 없음"))

    region_limited = [rg for rg in posting.region if rg and rg not in {"전국", "미확인"}]
    if region_limited:
        hit = next((rg for rg in region_limited if rg[:2] in profile.region or rg in profile.region), None)
        gates.append(
            Gate(
                id="region",
                label="지역",
                status="pass" if hit else "fail",
                detail=(f"공고 지역 {', '.join(region_limited)} · 프로필 {profile.region}")
                + ("" if hit else " — 대상 지역이 아님"),
                evidence="공고의 대상 지역과 프로필 주소지 비교",
            )
        )
    else:
        gates.append(Gate(id="region", label="지역", status="pass", detail="지역 제한 없음"))

    if posting.entry_fee_krw > 0 and profile.constraints.no_fee:
        gates.append(
            Gate(
                id="fee",
                label="참가비",
                status="fail",
                detail=f"참가비 {posting.entry_fee_krw:,}원 · 이 프로필은 과금 금지",
                evidence="프로필 제약: 참가비 없는 사업만",
            )
        )
    else:
        gates.append(Gate(id="fee", label="참가비", status="pass", detail=f"{posting.entry_fee_krw:,}원"))

    if posting.onsite_required and profile.constraints.online_only:
        gates.append(
            Gate(
                id="onsite",
                label="현장 참여",
                status="fail",
                detail="현장 참여·방문 접수 필요 · 이 프로필은 온라인만",
                evidence="프로필 제약: 온라인으로 끝나는 사업만",
            )
        )
    else:
        gates.append(
            Gate(id="onsite", label="현장 참여", status="pass", detail="현장 참여 불필요" if not posting.onsite_required else "현장 참여 허용")
        )

    if not posting.detail_available:
        gates.append(
            Gate(
                id="source",
                label="원문 확보",
                status="unknown",
                detail="포털 요약만 수집됨 · 자격요건 원문 없음",
                evidence="상세 공고문을 열어야 자격을 확정할 수 있다",
            )
        )
    else:
        gates.append(Gate(id="source", label="원문 확보", status="pass", detail="공고 원문 저장됨"))

    return gates


def blocking_reason(gates: list[Gate]) -> tuple[str, str] | None:
    """침묵해야 하는 관문이면 (gate_id, 사람이 읽을 사유)를 돌려준다."""
    for gate in gates:
        if gate.status == "fail":
            return gate.id, f"{gate.label}: {gate.detail}"
    return None


# --------------------------------------------------------------------- 적합도
_INTEREST_HINTS = {
    "AI": ["ai", "인공지능", "생성형", "머신러닝"],
    "앱·게임 개발": ["게임", "웹", "앱", "소프트웨어", "개발", "해커톤", "코딩"],
    "영상 제작": ["영상", "숏폼", "광고", "콘텐츠", "쇼츠"],
    "교육·강의": ["교육", "강의", "멘토링", "컨설팅", "코치", "프로그램"],
    "수출": ["수출", "해외", "전시", "컨소시엄"],
}


def fit_score(posting: Posting, profile: Profile) -> tuple[int, list[str]]:
    """관심 분야·상금·준비 부담으로 0~100 적합도를 계산한다(규칙 기반)."""
    haystack = f"{posting.title} {posting.category} {posting.benefit} {posting.raw_text}".lower()
    hits: list[str] = []
    score = 30
    for interest in profile.interests:
        keywords = _INTEREST_HINTS.get(interest, [interest.lower()])
        if any(word in haystack for word in keywords):
            hits.append(interest)
            score += 14
    if posting.cash_prize >= 2_000_000:
        score += 12
    elif posting.cash_prize > 0:
        score += 5
    if posting.detail_available is False:
        score -= 10
    if posting.onsite_required:
        score -= 8
    return max(0, min(100, score)), hits


# --------------------------------------------------------------------- 정책
@dataclass
class PolicyInput:
    posting: Posting
    profile: Profile
    gates: list[Gate]
    assessment: Assessment | None
    days_left: int


def decide(inp: PolicyInput) -> tuple[str, str]:
    """관문·심사 결과를 결정(act/watch/hold/silent)과 사유로 바꾼다."""
    blocked = blocking_reason(inp.gates)
    if blocked:
        return "silent", blocked[1]

    if any(g.id == "source" and g.status == "unknown" for g in inp.gates):
        return "hold", "원문 미확보: 공고 요약만 있어 자격요건을 확정할 수 없음 — 담당자 확인이 필요함"

    if inp.assessment is None:
        return "hold", "자격 심사 결과가 없어 확정하지 못함"

    if inp.assessment.eligibility == "ineligible":
        fails = [r for r in inp.assessment.requirements if r.satisfied == "false"]
        detail = fails[0].question if fails else inp.assessment.fit_reason
        return "silent", f"자격 미달: {detail}"

    unknown = [r for r in inp.assessment.requirements if r.satisfied == "unknown"]
    if inp.assessment.eligibility == "needs_check" or unknown:
        question = inp.assessment.open_questions[0] if inp.assessment.open_questions else (
            unknown[0].question if unknown else "자격요건 확인 필요"
        )
        return "hold", f"확인 필요: {question}"

    if not inp.posting.detail_available:
        return "hold", "공고 원문이 없어 자격을 확정할 수 없음"

    if inp.days_left <= inp.profile.preferences.lead_time_days:
        return "act", f"D-{inp.days_left} · 마감이 알림 기준({inp.profile.preferences.lead_time_days}일) 안에 들어옴"
    return "watch", f"D-{inp.days_left} · 마감까지 여유가 있어 준비물만 대기"
