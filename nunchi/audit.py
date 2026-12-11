"""직접 심사(폴백).

본 에이전트가 `save_assessment`를 부르지 않고 끝나는 경우가 있다(작은 모델에서 흔하다).
그때 판정을 비워 두면 사용자는 아무것도 받지 못하므로, 같은 지시문으로 심사관을
한 번 더 호출해 JSON을 받아 온다. 실행 기록에는 '폴백으로 심사함'을 남긴다.
"""

from __future__ import annotations

import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from .models import Assessment, Posting, Profile
from .prompts import AUDITOR_PROMPT


def _extract_json(text: str) -> dict | None:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            candidate = text[start : end + 1]
    if not candidate:
        return None
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None


def direct_audit(model, posting: Posting, profile: Profile) -> Assessment | None:
    """심사관 지시문으로 한 번 더 물어 자격 판정을 받는다."""
    profile_json = profile.model_dump_json(indent=2)
    human = (
        "다음 공고 원문과 프로필로 자격을 판정하고, 지시된 JSON만 출력하세요.\n\n"
        f"[공고] {posting.title}\n{posting.raw_text}\n\n[프로필]\n{profile_json}"
    )
    try:
        reply = model.invoke([SystemMessage(AUDITOR_PROMPT), HumanMessage(human)])
    except Exception:  # noqa: BLE001 - 폴백 실패는 상위에서 처리
        return None
    content = reply.content
    if isinstance(content, list):
        content = "\n".join(str(b.get("text", "")) if isinstance(b, dict) else str(b) for b in content)
    payload = _extract_json(str(content or ""))
    if not payload:
        return None
    try:
        assessment = Assessment(**payload)
    except Exception:  # noqa: BLE001
        return None
    return assessment if assessment.requirements else None
