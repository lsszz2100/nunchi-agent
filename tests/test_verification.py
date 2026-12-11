"""사후 검증 계층 테스트 — 인용 대조·판정-근거 일치·중복 판정."""

from __future__ import annotations

import pytest

from nunchi.models import Assessment, Posting, Requirement
from nunchi.rules import quotes_grounded, reconcile, verify_requirements
from nunchi.store import title_key


def test_reconcile_downgrades_inconsistent_needs_check() -> None:
    assessment = Assessment(
        eligibility="needs_check",
        requirements=[Requirement(axis="region", quote="충청북도에 주소지를 두고 있는", satisfied="false")],
    )
    fixed, warnings = reconcile(assessment)
    assert fixed.eligibility == "ineligible"
    assert warnings


def test_reconcile_promotes_all_true_to_eligible() -> None:
    assessment = Assessment(
        eligibility="needs_check",
        requirements=[
            Requirement(axis="age", quote="만 14세 이상 개인 또는 팀", satisfied="true"),
            Requirement(axis="entity", quote="개인 또는 팀", satisfied="true"),
        ],
    )
    fixed, warnings = reconcile(assessment)
    assert fixed.eligibility == "eligible"
    assert warnings


def test_reconcile_keeps_unknown_as_needs_check() -> None:
    assessment = Assessment(
        eligibility="eligible",
        requirements=[Requirement(axis="experience", quote="보드게임을 만들어 본 경험이 있는", satisfied="unknown")],
    )
    fixed, _ = reconcile(assessment)
    assert fixed.eligibility == "needs_check"


def test_quote_grounding_ignores_whitespace_and_punctuation() -> None:
    raw = "■ 지원 자격\n- 응모 대상: 제한 없음(청소년•대학생•일반 누구나)"
    assert quotes_grounded("응모 대상 제한 없음 청소년 대학생 일반 누구나", raw)


def test_short_quote_is_not_grounded() -> None:
    assert not quotes_grounded("개인", "개인 또는 팀")


def test_verify_marks_ungrounded_as_unknown() -> None:
    reqs = [
        Requirement(axis="age", quote="참가 대상 : 만 14세 이상 개인 또는 팀", satisfied="true"),
        Requirement(axis="region", quote="강원특별자치도 주민 50% 이상", satisfied="true"),
    ]
    checked, warnings = verify_requirements(reqs, "■ 참가 대상 : 만 14세 이상 개인 또는 팀")
    assert checked[0].satisfied == "true"
    assert checked[1].satisfied == "unknown"
    assert len(warnings) == 1


def test_title_similarity_catches_reposted_program(tmp_path) -> None:
    import shutil

    from nunchi.store import DATA, Store

    work = tmp_path / "data"
    work.mkdir()
    for name in ("postings.json", "profile.json"):
        shutil.copy(DATA / name, work / name)
    store = Store(data_dir=work)
    original = store.posting("bz-128336")
    store.mark_seen(original)
    reposted = original.model_copy(update={"id": "test-repost", "title": original.title + " (재공고)"})
    assert store.find_duplicate(reposted) == original.id


def test_posting_days_left() -> None:
    from datetime import date

    posting = Posting(
        id="x", portal="p", url="u", title="t", host="h", apply_end="2026-12-20"
    )
    assert posting.days_left(date(2026, 12, 11)) == 9
