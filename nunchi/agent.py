"""Deep Agents 하네스 조립.

- 본 에이전트: 사서함 이벤트를 받아 읽고, 판단하고, 결과물을 남긴다.
- 서브에이전트 '자격심사관': 원문 인용이 붙은 자격 판정 JSON을 만든다.
- 서브에이전트 '서류준비원': 자격이 확인된 공고의 체크리스트·초안을 만든다.
- 승인 게이트: send_email은 interrupt_on으로 멈추고 사용자 결정을 받는다.
- 파일 권한: 비밀 파일 읽기 금지, 결과물 폴더만 쓰기 허용.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.memory import MemorySaver

from .prompts import AUDITOR_PROMPT, MAIN_SYSTEM_PROMPT, PREPARER_PROMPT
from .tools import EXTERNAL_TOOLS, ToolContext, build_tools

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash",
    "openai": "gpt-4.1-mini",
    "anthropic": "claude-sonnet-4-5",
    "openai_compatible": "gpt-4.1-mini",
}


class MissingModelError(RuntimeError):
    pass


def _make_gemini(model_name: str, temperature: float):
    """무료 등급의 분당 호출 한도를 피하려고 호출 간격을 스스로 벌리는 Gemini 모델."""
    from langchain_google_genai import ChatGoogleGenerativeAI
    from pydantic import PrivateAttr

    interval = float(os.getenv("NUNCHI_MIN_INTERVAL", "4"))

    class PacedGemini(ChatGoogleGenerativeAI):
        _last_at: float = PrivateAttr(default=0.0)

        def _generate(self, *args: Any, **kwargs: Any):
            wait = interval - (time.monotonic() - self._last_at)
            if wait > 0:
                time.sleep(wait)
            type(self)._last_at = time.monotonic()
            self._last_at = time.monotonic()
            return super()._generate(*args, **kwargs)

    return PacedGemini(model=model_name, temperature=temperature, timeout=180, max_retries=4)


def build_model(temperature: float = 0.0, model_name: str | None = None) -> BaseChatModel:
    """환경변수만 보고 모델을 고른다. 키가 없으면 어떻게 설정하는지 알려 준다.

    NUNCHI_PROVIDER = gemini | openai | anthropic | openai_compatible
    """
    provider = (os.getenv("NUNCHI_PROVIDER") or "").strip().lower()
    model_name = model_name or os.getenv("NUNCHI_MODEL")

    if not provider:
        if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            provider = "gemini"
        elif os.getenv("OPENAI_API_KEY"):
            provider = "openai"
        elif os.getenv("ANTHROPIC_API_KEY"):
            provider = "anthropic"
        elif os.getenv("NUNCHI_BASE_URL"):
            provider = "openai_compatible"

    if provider == "gemini":
        return _make_gemini(model_name or DEFAULT_MODELS["gemini"], temperature)
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model_name or DEFAULT_MODELS["openai"], temperature=temperature, timeout=120, max_retries=2)
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model_name or DEFAULT_MODELS["anthropic"], temperature=temperature, timeout=120, max_retries=2)
    if provider == "openai_compatible":
        from langchain_openai import ChatOpenAI

        base_url = os.getenv("NUNCHI_BASE_URL")
        if not base_url:
            raise MissingModelError("NUNCHI_PROVIDER=openai_compatible 이면 NUNCHI_BASE_URL이 필요합니다.")
        return ChatOpenAI(
            model=model_name or DEFAULT_MODELS["openai_compatible"],
            base_url=base_url,
            api_key=os.getenv("NUNCHI_API_KEY", "not-needed"),
            temperature=temperature,
            timeout=180,
            max_retries=2,
        )

    raise MissingModelError(
        "LLM 키가 없습니다. GEMINI_API_KEY 또는 OPENAI_API_KEY를 넣거나, "
        "NUNCHI_PROVIDER=openai_compatible 과 NUNCHI_BASE_URL/NUNCHI_MODEL을 지정하세요. "
        "키 없이 화면만 보려면 `python -m nunchi.run replay`를 쓰면 됩니다."
    )


MAIN_POOL = "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.6-flash,gemini-3.5-flash"
JUDGE_POOL = "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.5-flash,gemini-3.6-flash"


def candidate_models(role: str = "main") -> list[BaseChatModel]:
    """한도(429)에 부딪혔을 때 갈아탈 모델 후보.

    role=main  : 대화·도구 호출이 많은 본 에이전트(가벼운 모델 우선)
    role=judge : 자격 판정을 맡는 서브에이전트(정확도 우선)
    NUNCHI_MODEL_POOL / NUNCHI_JUDGE_POOL 로 바꿀 수 있다.
    """
    env_key = "NUNCHI_JUDGE_POOL" if role == "judge" else "NUNCHI_MODEL_POOL"
    default = JUDGE_POOL if role == "judge" else MAIN_POOL
    pool = os.getenv(env_key) or default
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        return [build_model()]
    names = [n.strip() for n in pool.split(",") if n.strip()]
    return [build_model(model_name=name) for name in names]


def build_agent(
    ctx: ToolContext,
    model: BaseChatModel | None = None,
    *,
    judge: BaseChatModel | None = None,
    checkpointer: Any | None = None,
):
    from deepagents import create_deep_agent
    from deepagents.backends import FilesystemBackend
    from deepagents.middleware.filesystem import FilesystemPermission

    tools = build_tools(ctx)
    by_name = {t.name: t for t in tools}

    auditor_tools = [
        by_name["read_posting"],
        by_name["read_posting_source"],
        by_name["read_profile"],
        by_name["search_postings"],
        by_name["check_history"],
    ]
    preparer_tools = [
        by_name["read_posting"],
        by_name["read_posting_source"],
        by_name["read_profile"],
        by_name["save_artifact"],
    ]

    agent = create_deep_agent(
        model=model or build_model(),
        tools=tools,
        system_prompt=MAIN_SYSTEM_PROMPT,
        memory=["AGENTS.md"],
        skills=["./skills/"],
        subagents=[
            {
                "name": "eligibility_auditor",
                "description": "공고 원문과 프로필을 대조해 자격요건을 판정하고, 근거 인용이 붙은 JSON을 돌려준다.",
                "system_prompt": AUDITOR_PROMPT,
                "tools": auditor_tools,
                "model": judge or build_model(model_name=DEFAULT_MODELS["gemini"]),
            },
            {
                "name": "application_preparer",
                "description": "자격이 확인된 공고의 제출 체크리스트와 신청서·메일 초안을 만든다.",
                "system_prompt": PREPARER_PROMPT,
                "tools": preparer_tools,
            },
        ],
        backend=FilesystemBackend(root_dir=ROOT, virtual_mode=True),
        permissions=[
            FilesystemPermission(operations=["write"], paths=["/data/runs/**"], mode="allow"),
            FilesystemPermission(operations=["read", "write"], paths=["/**/.env", "/**/*secret*", "/**/*key*"], mode="deny"),
        ],
        interrupt_on={name: True for name in EXTERNAL_TOOLS},
        checkpointer=checkpointer if checkpointer is not None else MemorySaver(),
        name="nunchi",
    )
    return agent
