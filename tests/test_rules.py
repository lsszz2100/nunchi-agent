"""규칙 엔진 단위 테스트 — LLM 없이 돌아간다."""

from __future__ import annotations

from datetime import date

import pytest

from nunchi.models import Assessment, Profile, Requirement
from nunchi.rules import blocking_reason, decide, fit_score, prefilter, quotes_grounded, verify_requirements
from nunchi.store import Store, title_key

TODAY = date(2026, 12, 11)


@pytest.fixture()
def store() -> Store:
    return Store()


@pytest.fixture()
def profile(store: Store) -> Profile:
    return store.profile("person")


def test_postings_load(store: Store) -> None:
    assert len(list(store.postings())) >= 15


def test_mirror_detected_as_duplicate(store: Store) -> None:
    posting = store.posting("bz-128336-mirror")
    assert store.find_duplicate(posting) == "bz-128336"


def test_title_key_ignores_year_and_punctuation() -> None:
    a = title_key("2026 saaskr 게임 어워드 - AI로 만든 웹게임", "saaskr")
    b = title_key("2027 saaskr 게임 어워드  AI로 만든 웹게임", "saaskr")
    assert a == b


def test_expired_posting_is_blocked(store: Store, profile: Profile) -> None:
    posting = store.posting("wv-111628")
    gates = prefilter(posting, profile, today_date=TODAY, duplicate_of=None, ledger_status=None)
    reason = blocking_reason(gates)
    assert reason is not None and reason[0] == "deadline"


def test_fee_and_onsite_gates(store: Store, profile: Profile) -> None:
    posting = store.posting("bz-128331")
    posting = posting.model_copy(update={"entry_fee_krw": 10000})
    gates = prefilter(posting, profile, today_date=TODAY, duplicate_of=None, ledger_status=None)
    assert blocking_reason(gates)[0] == "fee"


def test_onsite_gate_pass_when_profile_allows(store: Store) -> None:
    business = store.profile("business")
    posting = store.posting("bz-128331")
    gates = prefilter(posting, business, today_date=TODAY, duplicate_of=None, ledger_status=None)
    assert blocking_reason(gates) is None


def test_quote_grounding() -> None:
    raw = "■ 지원 자격\n- 보드게임을 만들어 본 경험이 있는 개인 또는 팀"
    assert quotes_grounded("보드게임을 만들어 본 경험이 있는 개인 또는 팀", raw)
    assert not quotes_grounded("보드게임 제작 경력 3년 이상", raw)


def test_ungrounded_quote_downgrades_verdict() -> None:
    req = Requirement(axis="experience", question="경험?", quote="보드게임 제작 경력 3년 이상", satisfied="true")
    checked, warnings = verify_requirements([req], "보드게임을 만들어 본 경험이 있는 개인 또는 팀")
    assert checked[0].satisfied == "unknown"
    assert warnings


def test_policy_silent_on_ineligible(store: Store, profile: Profile) -> None:
    posting = store.posting("wv-112589")
    gates = prefilter(posting, profile, today_date=TODAY, duplicate_of=None, ledger_status=None)
    assessment = Assessment(
        eligibility="ineligible",
        requirements=[Requirement(axis="region", question="충북 주소?", quote="충청북도에 주소지를 두고 있는", satisfied="false")],
    )
    decision, reason = decide(
        __import__("nunchi.rules", fromlist=["PolicyInput"]).PolicyInput(
            posting=posting, profile=profile, gates=gates, assessment=assessment, days_left=posting.days_left(TODAY)
        )
    )
    assert decision == "silent" and "자격 미달" in reason


def test_policy_hold_when_unknown(store: Store, profile: Profile) -> None:
    posting = store.posting("wv-112650")
    gates = prefilter(posting, profile, today_date=TODAY, duplicate_of=None, ledger_status=None)
    assessment = Assessment(
        eligibility="needs_check",
        requirements=[Requirement(axis="experience", question="보드게임 제작 경험?", quote="보드게임을 만들어 본 경험이 있는", satisfied="unknown")],
        open_questions=["보드게임을 직접 만들어 본 적이 있나요?"],
    )
    decision, reason = decide(
        __import__("nunchi.rules", fromlist=["PolicyInput"]).PolicyInput(
            posting=posting, profile=profile, gates=gates, assessment=assessment, days_left=posting.days_left(TODAY)
        )
    )
    assert decision == "hold" and "보드게임" in reason


def test_policy_act_within_lead_time(store: Store, profile: Profile) -> None:
    posting = store.posting("wv-112277")
    gates = prefilter(posting, profile, today_date=TODAY, duplicate_of=None, ledger_status=None)
    assessment = Assessment(
        eligibility="eligible",
        requirements=[Requirement(axis="entity", question="개인 가능?", quote="제한 없음(청소년•대학생•일반 누구나)", satisfied="true")],
    )
    decision, _ = decide(
        __import__("nunchi.rules", fromlist=["PolicyInput"]).PolicyInput(
            posting=posting, profile=profile, gates=gates, assessment=assessment, days_left=posting.days_left(TODAY)
        )
    )
    assert decision == "act"


def test_fit_score_prefers_ai_and_prize(store: Store, profile: Profile) -> None:
    good, hits = fit_score(store.posting("wv-112589"), profile)
    weak, _ = fit_score(store.posting("wv-112474"), profile)
    assert good > weak
    assert "영상 제작" in hits or "AI" in hits


def test_ledger_blocks_resubmission(store: Store, profile: Profile) -> None:
    posting = store.posting("wv-112277")
    gates = prefilter(posting, profile, today_date=TODAY, duplicate_of=None, ledger_status="submitted")
    assert blocking_reason(gates)[0] == "ledger"
