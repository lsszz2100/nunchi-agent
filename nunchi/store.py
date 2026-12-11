"""공고·프로필·이벤트·상태(장부) 저장소.

파일만으로 동작한다. DB가 없어도 되고, 실행 기록과 화면이 같은 파일을 읽는다.
"""

from __future__ import annotations

import difflib
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from .models import Posting, Profile

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATE_DIR = DATA / "state"


def _read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as fp:
        return json.load(fp)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2)
        fp.write("\n")


class Store:
    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir or DATA
        self.state_dir = self.data_dir / "state"
        self._postings = self._load_postings()
        self._profiles = self._load_profiles()
        self.state = self._load_state()

    # ---------------------------------------------------------------- loading
    def _load_postings(self) -> dict[str, Posting]:
        payload = _read_json(self.data_dir / "postings.json")
        postings: dict[str, Posting] = {}
        for raw in payload["postings"]:
            postings[raw["id"]] = Posting(**raw)
        return postings

    def _load_profiles(self) -> dict[str, Profile]:
        payload = _read_json(self.data_dir / "profile.json")
        return {pid: Profile(**{**body, "profile_id": pid}) for pid, body in payload["profiles"].items()}

    def _load_state(self) -> dict[str, Any]:
        path = self.state_dir / "state.json"
        if path.exists():
            return _read_json(path)
        return {"active_profile": "person", "seen": {}, "ledger": [], "revisions": {}, "decisions": {}}

    def save_state(self) -> None:
        _write_json(self.state_dir / "state.json", self.state)

    def reset_state(self) -> None:
        self.state = {"active_profile": "person", "seen": {}, "ledger": [], "revisions": {}, "decisions": {}}
        self.save_state()

    # ---------------------------------------------------------------- postings
    def postings(self) -> Iterable[Posting]:
        return self._postings.values()

    def base_posting(self, posting_id: str) -> Posting | None:
        """개정(revision)을 적용하기 전의 원본 공고."""
        return self._postings.get(posting_id)

    def posting(self, posting_id: str) -> Posting:
        posting = self._postings.get(posting_id)
        if posting is None:
            raise KeyError(f"unknown posting: {posting_id}")
        revision = self.state.get("revisions", {}).get(posting_id)
        if revision:
            patch = dict(revision["patch"])
            append = patch.pop("raw_text_append", None)
            merged = posting.model_dump()
            merged.update(patch)
            if append:
                merged["raw_text"] = merged["raw_text"] + append
            merged["revision"] = revision["revision"]
            return Posting(**merged)
        return posting

    def apply_revision(self, posting_id: str, patch: dict[str, Any]) -> Posting:
        current = self.posting(posting_id)
        entry = self.state.setdefault("revisions", {}).get(posting_id, {"revision": current.revision})
        entry["revision"] = entry["revision"] + 1
        entry["patch"] = {**entry.get("patch", {}), **patch}
        entry["at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self.state["revisions"][posting_id] = entry
        self.save_state()
        return self.posting(posting_id)

    # ---------------------------------------------------------------- profile
    def profile(self, profile_id: str | None = None) -> Profile:
        pid = profile_id or self.state.get("active_profile", "person")
        return self._profiles[pid]

    def profiles(self) -> dict[str, Profile]:
        return self._profiles

    def set_profile(self, profile_id: str) -> Profile:
        if profile_id not in self._profiles:
            raise KeyError(f"unknown profile: {profile_id}")
        self.state["active_profile"] = profile_id
        self.save_state()
        return self._profiles[profile_id]

    def add_history(self, posting_id: str, status: str, note: str = "") -> None:
        self.state.setdefault("ledger", []).append(
            {
                "posting_id": posting_id,
                "status": status,
                "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "note": note,
            }
        )
        self.save_state()

    def ledger_status(self, posting_id: str) -> str | None:
        for row in reversed(self.state.get("ledger", [])):
            if row["posting_id"] == posting_id:
                return row["status"]
        return None

    def ledger(self) -> list[dict[str, Any]]:
        return list(self.state.get("ledger", []))

    # ---------------------------------------------------------------- seen/dedupe
    def mark_seen(self, posting: Posting, at: datetime | None = None) -> None:
        self.state.setdefault("seen", {})[posting.id] = {
            "at": (at or datetime.now().astimezone()).isoformat(timespec="seconds"),
            "title_key": title_key(posting.title, posting.host),
            "host": posting.host.lower().strip(),
            "norm_title": normalize_title(posting.title),
        }
        self.save_state()

    def find_duplicate(self, posting: Posting) -> str | None:
        """같은 사업이 다른 포털에 올라온 경우와 재수집을 모두 잡는다."""
        if posting.mirror_of:
            return posting.mirror_of
        key = title_key(posting.title, posting.host)
        for seen_id, info in self.state.get("seen", {}).items():
            if seen_id == posting.id:
                continue
            if info.get("title_key") == key:
                seen = self._postings.get(seen_id)
                if seen is not None and seen.mirror_of:
                    return seen.mirror_of
                return seen_id
            # 같은 주최·기관이 제목만 살짝 바꿔 다시 올린 경우(재공고·오탈자 수정)
            same_host = info.get("host") == posting.host.lower().strip()
            if same_host and info.get("norm_title"):
                ratio = difflib.SequenceMatcher(None, normalize_title(posting.title), info["norm_title"]).ratio()
                if ratio >= 0.92:
                    return seen_id
        return None

    def record_decision(self, decision_payload: dict[str, Any]) -> None:
        self.state.setdefault("decisions", {})[decision_payload["event_id"]] = decision_payload["decision"]
        self.save_state()


def normalize_title(title: str) -> str:
    """제목 비교용 정규화: 공백·기호·연도 표기를 없앤다."""
    cleaned = "".join(ch for ch in title.lower() if ch.isalnum())
    return cleaned.replace("2026", "").replace("2027", "")


def title_key(title: str, host: str) -> str:
    """공고 제목·기관을 비교 가능한 키로 만든다(공백·기호·연도 표기 제거)."""
    cleaned = "".join(ch for ch in title.lower() if ch.isalnum())
    cleaned = cleaned.replace("2026", "").replace("2027", "")
    return f"{host.lower()}::{cleaned[:64]}"


def today() -> date:
    return datetime.now().astimezone().date()
