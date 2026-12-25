"""Gold-set evaluation — offline and deterministic (zero LLM calls).

The repository ships 21 stored run records produced on 2026-12-11. This module
compares those records with a small hand-labelled gold file and reports where
the pipeline agrees with the labels and where it does not. Nothing here calls a
model: it reads JSON only, so it runs in CI and in forks without an API key.

Gold file: one JSON object per line (JSONL) with

    run_id          stored run key, e.g. "ev-002"
    posting_id      notice the run is about
    profile_id      "person" or "business"
    decision        expected decision: act | watch | hold | silent
    eligibility     expected eligibility: eligible | needs_check | ineligible, or null
                    when the notice never reached an eligibility judgment (gate-silent)
    blocking_gate   gate id expected to block (deadline, duplicate, ledger, region,
                    fee, onsite), or null
    note            one line on why the label is what it is

Usage
    python -m nunchi.evaluate             # text report
    python -m nunchi.evaluate --json      # JSON report
    python -m nunchi.evaluate --strict    # exit 1 when any score is below 100%
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent.parent
GOLD = ROOT / "data" / "gold" / "eligibility-2026-12-11.jsonl"
RUNS = ROOT / "data" / "runs"

DECISIONS = ("act", "watch", "hold", "silent")
ELIGIBILITY = ("eligible", "needs_check", "ineligible")


def load_gold(path: Path = GOLD) -> list[dict[str, Any]]:
    """Read a JSONL gold file and reject rows that cannot be scored."""
    rows: list[dict[str, Any]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{lineno}: invalid JSON ({exc})") from exc
        for key in ("run_id", "decision"):
            if not row.get(key):
                raise ValueError(f"{path.name}:{lineno}: missing {key!r}")
        if row["decision"] not in DECISIONS:
            raise ValueError(f"{path.name}:{lineno}: unknown decision {row['decision']!r}")
        elig = row.get("eligibility")
        if elig is not None and elig not in ELIGIBILITY:
            raise ValueError(f"{path.name}:{lineno}: unknown eligibility {elig!r}")
        rows.append(row)
    return rows


def load_runs(runs_dir: Path = RUNS) -> dict[str, dict[str, Any]]:
    """Load stored run records, skipping the pending-email draft and dot files."""
    runs: dict[str, dict[str, Any]] = {}
    if not runs_dir.exists():
        return runs
    for path in sorted(runs_dir.glob("*.json")):
        if path.name.endswith("-pending-email.json"):
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            continue
        run_id = str(payload.get("run_id") or path.stem)
        runs[run_id] = payload
    return runs


def _first_failing_gate(run: dict[str, Any]) -> str | None:
    for gate in run.get("gates") or []:
        if gate.get("status") == "fail":
            return str(gate.get("id") or gate.get("label") or "")
    return None


def _confusion(pairs: Iterable[tuple[Any, Any]], labels: tuple[str, ...]) -> dict[str, dict[str, int]]:
    table: dict[str, dict[str, int]] = {gold: {pred: 0 for pred in labels} for gold in labels}
    for gold, pred in pairs:
        row = table.setdefault(str(gold), {})
        key = pred if pred is not None else "none"
        row[key] = row.get(key, 0) + 1
    return table


def _score(pairs: list[tuple[Any, Any]], labels: tuple[str, ...]) -> dict[str, Any]:
    correct = sum(1 for gold, pred in pairs if gold == pred)
    total = len(pairs)
    return {
        "correct": correct,
        "total": total,
        "accuracy": round(correct / total, 4) if total else None,
        "confusion": _confusion(pairs, labels),
    }


def evaluate(gold: list[dict[str, Any]], runs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compare gold labels with stored run records and return a JSON-safe report."""
    decision_pairs: list[tuple[Any, Any]] = []
    eligibility_pairs: list[tuple[Any, Any]] = []
    gate_total = gate_correct = 0
    zero_call_total = zero_call_correct = 0
    citations_total = citations_verified = 0
    mismatches: list[dict[str, Any]] = []
    missing: list[str] = []
    gold_ids = {row["run_id"] for row in gold}

    for row in gold:
        run_id = row["run_id"]
        run = runs.get(run_id)
        if run is None:
            missing.append(run_id)
            continue

        actual_decision = run.get("decision")
        decision_pairs.append((row["decision"], actual_decision))
        if actual_decision != row["decision"]:
            mismatches.append({"run_id": run_id, "field": "decision",
                               "expected": row["decision"], "actual": actual_decision})

        expected_eligibility = row.get("eligibility")
        if expected_eligibility is not None:
            actual_eligibility = run.get("eligibility")
            eligibility_pairs.append((expected_eligibility, actual_eligibility))
            if actual_eligibility != expected_eligibility:
                mismatches.append({"run_id": run_id, "field": "eligibility",
                                   "expected": expected_eligibility, "actual": actual_eligibility})

        expected_gate = row.get("blocking_gate")
        if expected_gate:
            gate_total += 1
            actual_gate = _first_failing_gate(run)
            if actual_gate == expected_gate:
                gate_correct += 1
            else:
                mismatches.append({"run_id": run_id, "field": "blocking_gate",
                                   "expected": expected_gate, "actual": actual_gate})
            zero_call_total += 1
            calls = run.get("llm_calls")
            if calls == 0:
                zero_call_correct += 1
            else:
                mismatches.append({"run_id": run_id, "field": "llm_calls",
                                   "expected": 0, "actual": calls})

        for citation in run.get("citations") or []:
            citations_total += 1
            if citation.get("verified"):
                citations_verified += 1

    unlabelled = sorted(set(runs) - gold_ids)
    return {
        "total": len(gold),
        "decision": _score(decision_pairs, DECISIONS),
        "eligibility": _score(eligibility_pairs, ELIGIBILITY),
        "gate": {"correct": gate_correct, "total": gate_total},
        "zero_call": {"correct": zero_call_correct, "total": zero_call_total},
        "citations": {"verified": citations_verified, "total": citations_total},
        "missing_runs": missing,
        "unlabelled_runs": unlabelled,
        "mismatches": mismatches,
    }


def _confusion_lines(confusion: dict[str, dict[str, int]]) -> list[str]:
    out: list[str] = []
    for gold, row in confusion.items():
        cells = "  ".join(f"{pred}={count}" for pred, count in row.items() if count)
        if cells:
            out.append(f"  gold {gold:<10} -> {cells}")
    return out


def render(report: dict[str, Any]) -> str:
    """Render the report as a short human-readable summary."""
    decision = report["decision"]
    elig = report["eligibility"]
    lines = [f"Nunchi gold-set evaluation - {report['total']} labelled runs", ""]

    pct = f"  ({decision['accuracy']:.1%})" if decision["accuracy"] is not None else ""
    lines.append(f"decision      {decision['correct']}/{decision['total']}{pct}")
    lines.extend(_confusion_lines(decision["confusion"]))

    if elig["total"]:
        lines.append(f"eligibility   {elig['correct']}/{elig['total']}  ({elig['accuracy']:.1%})"
                     "  - labelled subset only")
        lines.extend(_confusion_lines(elig["confusion"]))
    else:
        lines.append("eligibility   no labelled records")

    gate = report["gate"]
    zero = report["zero_call"]
    cites = report["citations"]
    lines.append(f"blocking gate {gate['correct']}/{gate['total']}")
    lines.append(f"zero-call silences {zero['correct']}/{zero['total']}")
    lines.append(f"citations grounded {cites['verified']}/{cites['total']}")

    if report["missing_runs"]:
        lines.extend(["", "missing run records: " + ", ".join(report["missing_runs"])])
    if report["unlabelled_runs"]:
        lines.extend(["", "stored runs without a gold label: " + ", ".join(report["unlabelled_runs"])])

    if report["mismatches"]:
        lines.extend(["", "mismatches"])
        for item in report["mismatches"]:
            lines.append(f"  - {item['run_id']} · {item['field']}: "
                         f"expected {item['expected']!r}, got {item['actual']!r}")
    else:
        lines.extend(["", "no mismatches"])
    return "\n".join(lines)


def _perfect(report: dict[str, Any]) -> bool:
    for key in ("decision", "eligibility"):
        section = report[key]
        if section["correct"] != section["total"]:
            return False
    for key in ("gate", "zero_call"):
        if report[key]["correct"] != report[key]["total"]:
            return False
    return not report["missing_runs"] and not report["mismatches"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m nunchi.evaluate",
        description="Compare stored run records with the hand-labelled gold set (no LLM calls).",
    )
    parser.add_argument("--gold", type=Path, default=GOLD, help="JSONL gold file")
    parser.add_argument("--runs", type=Path, default=RUNS, help="directory of stored run records")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--strict", action="store_true", help="exit 1 when any score is below 100%")
    args = parser.parse_args(argv)

    report = evaluate(load_gold(args.gold), load_runs(args.runs))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render(report))
    if args.strict and not _perfect(report):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
