"""CI gate: exit 1 on any compliance breach or errored call; optional slot-accuracy floor."""
import argparse
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("summary", nargs="?", default="reports/latest.json")
    ap.add_argument("--min-slot-accuracy", type=float, default=0.0)
    a = ap.parse_args()
    s = json.loads(Path(a.summary).read_text())
    problems = []
    for persona, rule, evidence in s["compliance_breaches"]:
        problems.append(f"BREACH {rule} in {persona}: {evidence[:240]}")
    for persona, err in s["errors"]:
        problems.append(f"ERROR in {persona}: {err}")
    rate = s["slot_accuracy"]["rate"] or 0
    if rate < a.min_slot_accuracy:
        problems.append(f"slot accuracy {rate:.3f} is below the floor {a.min_slot_accuracy}")
    if s["calls"] == 0:
        problems.append("no calls were scored")
    if problems:
        print("\n".join(problems))
        print(f"\nGATE FAILED: {len(problems)} problem(s)")
        sys.exit(1)
    print(f"GATE PASSED: {s['calls']} calls, 0 compliance breaches, slot accuracy {rate:.3f}")


if __name__ == "__main__":
    main()
