"""Gold-set evaluation tests — no LLM, no network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nunchi import evaluate as ev


def _write_gold(path: Path, rows: list[dict]) -> Path:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return path


def _write_runs(directory: Path, runs: list[dict]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for run in runs:
        (directory / f"{run['run_id']}.json").write_text(
            json.dumps(run, ensure_ascii=False), encoding="utf-8")
    return directory


def _run(run_id: str, decision: str, *, eligibility=None, gates=None,
         llm_calls: int = 0, citations=None) -> dict:
    return {"run_id": run_id, "decision": decision, "eligibility": eligibility,
            "gates": gates or [], "llm_calls": llm_calls, "citations": citations or []}


def _gate(gate_id: str, status: str) -> dict:
    return {"id": gate_id, "label": gate_id, "status": status}


def test_scores_decisions_and_confusion(tmp_path: Path) -> None:
    gold = [
        {"run_id": "a", "decision": "act", "eligibility": "eligible"},
        {"run_id": "b", "decision": "silent", "eligibility": None},
        {"run_id": "c", "decision": "hold", "eligibility": "needs_check"},
    ]
    runs = {
        "a": _run("a", "act", eligibility="eligible"),
        "b": _run("b", "watch"),
        "c": _run("c", "hold", eligibility="ineligible"),
    }
    report = ev.evaluate(gold, runs)

    assert report["decision"]["correct"] == 2
    assert report["decision"]["total"] == 3
    assert report["decision"]["accuracy"] == pytest.approx(0.6667, abs=1e-4)
    assert report["decision"]["confusion"]["silent"]["watch"] == 1
    assert report["eligibility"]["correct"] == 1
    assert report["eligibility"]["total"] == 2
    fields = {(m["run_id"], m["field"]) for m in report["mismatches"]}
    assert ("b", "decision") in fields
    assert ("c", "eligibility") in fields


def test_gate_and_zero_call_checks(tmp_path: Path) -> None:
    gold = [
        {"run_id": "g1", "decision": "silent", "eligibility": None, "blocking_gate": "deadline"},
        {"run_id": "g2", "decision": "silent", "eligibility": None, "blocking_gate": "region"},
        {"run_id": "g3", "decision": "silent", "eligibility": None, "blocking_gate": "duplicate"},
    ]
    runs = {
        "g1": _run("g1", "silent", gates=[_gate("deadline", "fail")], llm_calls=0),
        # region fails, but only after another gate already fails first
        "g2": _run("g2", "silent", gates=[_gate("onsite", "fail"), _gate("region", "fail")], llm_calls=0),
        # the right gate failed, but the model was still called
        "g3": _run("g3", "silent", gates=[_gate("duplicate", "fail")], llm_calls=4),
    }
    report = ev.evaluate(gold, runs)

    assert report["gate"] == {"correct": 2, "total": 3}
    assert report["zero_call"] == {"correct": 2, "total": 3}
    fields = {(m["run_id"], m["field"]) for m in report["mismatches"]}
    assert ("g2", "blocking_gate") in fields
    assert ("g3", "llm_calls") in fields


def test_missing_and_unlabelled_runs(tmp_path: Path) -> None:
    gold = [{"run_id": "known", "decision": "silent", "eligibility": None}]
    runs = {"known": _run("known", "silent"), "extra": _run("extra", "act")}
    report = ev.evaluate(gold, runs)

    assert report["missing_runs"] == []
    assert report["unlabelled_runs"] == ["extra"]

    report = ev.evaluate([{"run_id": "ghost", "decision": "silent", "eligibility": None}], runs)
    assert report["missing_runs"] == ["ghost"]
    assert report["decision"]["total"] == 0
    assert report["decision"]["accuracy"] is None


def test_citations_are_counted() -> None:
    gold = [{"run_id": "a", "decision": "act", "eligibility": "eligible"}]
    runs = {"a": _run("a", "act", eligibility="eligible",
                      citations=[{"quote": "x", "verified": True}, {"quote": "y", "verified": False}])}
    report = ev.evaluate(gold, runs)
    assert report["citations"] == {"verified": 1, "total": 2}


def test_load_runs_skips_pending_email_draft(tmp_path: Path) -> None:
    _write_runs(tmp_path, [_run("ev-001", "silent")])
    (tmp_path / "ev-007-f1-pending-email.json").write_text(
        json.dumps({"to": "a@b.c", "subject": "s", "body": "b"}), encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    runs = ev.load_runs(tmp_path)
    assert list(runs) == ["ev-001"]


def test_load_gold_rejects_bad_rows(tmp_path: Path) -> None:
    path = _write_gold(tmp_path / "bad.jsonl", [{"run_id": "a", "decision": "maybe"}])
    with pytest.raises(ValueError, match="unknown decision"):
        ev.load_gold(path)

    path = _write_gold(tmp_path / "bad2.jsonl", [{"run_id": "a", "decision": "act", "eligibility": "yes"}])
    with pytest.raises(ValueError, match="unknown eligibility"):
        ev.load_gold(path)

    path = tmp_path / "bad3.jsonl"
    path.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        ev.load_gold(path)


def test_cli_text_json_and_strict(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gold = _write_gold(tmp_path / "gold.jsonl", [
        {"run_id": "a", "decision": "act", "eligibility": "eligible"},
    ])
    runs_dir = _write_runs(tmp_path / "runs", [_run("a", "act", eligibility="ineligible")])

    assert ev.main(["--gold", str(gold), "--runs", str(runs_dir)]) == 0
    text = capsys.readouterr().out
    assert "eligibility" in text and "expected 'eligible', got 'ineligible'" in text

    assert ev.main(["--gold", str(gold), "--runs", str(runs_dir), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["decision"]["correct"] == 1

    assert ev.main(["--gold", str(gold), "--runs", str(runs_dir), "--strict"]) == 1
    capsys.readouterr()


def test_shipped_gold_covers_every_stored_run() -> None:
    report = ev.evaluate(ev.load_gold(), ev.load_runs())

    assert report["total"] == 21
    assert report["missing_runs"] == []
    assert report["unlabelled_runs"] == []
    assert report["decision"]["correct"] == report["decision"]["total"] == 21
    assert report["gate"]["correct"] == report["gate"]["total"] == 12
    assert report["zero_call"]["correct"] == report["zero_call"]["total"] == 12
    assert report["citations"]["verified"] == report["citations"]["total"] == 16
    # ev-007 is the one known reviewer disagreement: the record reconciles the
    # offline prototype requirement to "ineligible" while the decision stays hold.
    assert report["eligibility"]["total"] == 8
    assert [(m["run_id"], m["field"]) for m in report["mismatches"]] == [("ev-007", "eligibility")]
