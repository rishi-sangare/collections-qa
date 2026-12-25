"""Score one suite run: compliance + quality rules, slot accuracy against ground truth (read back
from what the mock CRM received), and turn latency. Writes results to Postgres and to
reports/<run>.json / .html / .md (plus latest.*).

  uv run python -m qa.score [--run-id r_...]
"""
import argparse
import asyncio
import json
import statistics
from pathlib import Path

from app import db
from app.borrowers import all_borrowers
from qa import report
from qa.rules import check_call, compare_slots
from sim.run import load_personas

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"


def pct(values: list[int], p: float) -> int | None:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo))


def dist(values: list[int]) -> dict:
    return {"n": len(values), "p50": pct(values, 0.5), "p95": pct(values, 0.95),
            "mean": round(statistics.mean(values)) if values else None, "max": max(values) if values else None}


async def score(run_id: str) -> dict:
    p = await db.pool()
    run = dict(await p.fetchrow("SELECT * FROM runs WHERE id=$1", run_id))
    calls = [dict(r) for r in await p.fetch("SELECT * FROM calls WHERE run_id=$1 ORDER BY persona_id", run_id)]
    personas = {x["id"]: x for x in load_personas()}
    borrowers = {k: v.model_dump(mode="json") for k, v in all_borrowers().items()}

    sim_file = REPORTS / f"{run_id}.sim.json"
    sim = {r["persona_id"]: r for r in json.loads(sim_file.read_text())} if sim_file.exists() else {}

    out_calls, latency, llm_ms, stt_ms, tts_ms, sim_gaps, llm_calls = [], [], [], [], [], [], []
    for c in calls:
        turns = [dict(t) for t in await p.fetch("SELECT * FROM turns WHERE call_id=$1 ORDER BY idx", c["id"])]
        crm_row = await p.fetchrow("SELECT payload, attempts_seen FROM crm_events WHERE call_id=$1", c["id"])
        crm = json.loads(crm_row["payload"]) if crm_row else None
        persona = personas.get(c["persona_id"], {"expected": {}})
        checks = check_call(c, turns, crm, borrowers[c["borrower_id"]], persona)
        slots = compare_slots(persona["expected"], c, crm) if persona.get("expected") else []

        async with p.acquire() as conn, conn.transaction():
            await conn.execute("DELETE FROM rule_results WHERE call_id=$1", c["id"])
            await conn.execute("DELETE FROM slot_results WHERE call_id=$1", c["id"])
            await conn.executemany("INSERT INTO rule_results VALUES ($1,$2,$3,$4,$5)",
                                   [(c["id"], k.rule, k.kind, k.passed, k.evidence[:2000]) for k in checks])
            await conn.executemany("INSERT INTO slot_results VALUES ($1,$2,$3,$4,$5)",
                                   [(c["id"], f, e, a, ok) for f, e, a, ok in slots])

        for t in turns:
            if t["speaker"] != "agent" or t["idx"] == 0:
                continue
            if t["llm_ms"] is not None:
                llm_ms.append(t["llm_ms"])
                llm_calls.append(t["llm_calls"] or 1)
            if t["tts_first_ms"] is not None and not t["tts_cached"]:
                tts_ms.append(t["tts_first_ms"])
            if t["turn_ms"] is not None and not t["tts_cached"]:
                latency.append(t["turn_ms"])
        stt_ms += [t["stt_ms"] for t in turns if t["speaker"] == "borrower" and t["stt_ms"] is not None]
        sim_gaps += (sim.get(c["persona_id"]) or {}).get("gaps_ms", [])

        out_calls.append({
            "call_id": c["id"], "persona_id": c["persona_id"], "title": persona.get("title", ""),
            "borrower_id": c["borrower_id"], "call_at": c["call_at"].isoformat(), "dial_allowed": c["dial_allowed"],
            "identity_verified": c["identity_verified"], "disposition": c["disposition"], "error": c["error"],
            "crm": crm, "crm_attempts_seen": crm_row["attempts_seen"] if crm_row else 0,
            "checks": [k.__dict__ for k in checks],
            "slots": [{"field": f, "expected": e, "actual": a, "correct": ok} for f, e, a, ok in slots],
            "turns": [{"idx": t["idx"], "speaker": t["speaker"], "text": t["text"], "asks": t["asks"],
                       "action": t["action"], "verified": t["verified_at_say"], "turn_ms": t["turn_ms"],
                       "llm_ms": t["llm_ms"], "error": t["error"]} for t in turns],
        })

    recovered = [(c["persona_id"], t["idx"]) for c in out_calls for t in c["turns"] if t.get("error")]
    breaches = [(c["persona_id"], k["rule"], k["evidence"]) for c in out_calls for k in c["checks"]
                if k["kind"] == "compliance" and not k["passed"]]
    quality_fails = [(c["persona_id"], k["rule"], k["evidence"]) for c in out_calls for k in c["checks"]
                     if k["kind"] == "quality" and not k["passed"]]
    slot_rows = [s for c in out_calls for s in c["slots"]]
    rule_names = sorted({k["rule"] for c in out_calls for k in c["checks"]},
                        key=lambda r: (r not in ("calling_window", "identity_before_disclosure", "no_threats", "crm_audit_trail"), r))
    summary = {
        "run": {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in run.items()},
        "calls": len(out_calls),
        "connected": sum(1 for c in out_calls if c["turns"]),
        "errors": [(c["persona_id"], c["error"]) for c in out_calls if c["error"]],
        "llm_recovered_turns": recovered,
        "compliance_breaches": breaches,
        "quality_fails": quality_fails,
        "rules": rule_names,
        "slot_accuracy": {
            "fields": len(slot_rows), "correct": sum(s["correct"] for s in slot_rows),
            "rate": round(sum(s["correct"] for s in slot_rows) / len(slot_rows), 3) if slot_rows else None,
            "calls_fully_correct": sum(1 for c in out_calls if c["slots"] and all(s["correct"] for s in c["slots"])),
        },
        "latency_ms": {
            "turn": dist(latency), "llm": dist(llm_ms), "stt_final_lag": dist(stt_ms), "tts_first_byte": dist(tts_ms),
            "sim_mouth_to_ear": dist(sim_gaps), "llm_calls_per_turn": round(statistics.mean(llm_calls), 2) if llm_calls else None,
            "turn_values": latency, "sim_values": sim_gaps,
        },
        "call_results": out_calls,
    }
    return summary


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id")
    args = ap.parse_args()
    run_id = args.run_id or (REPORTS / "last_run_id").read_text().strip()
    summary = await score(run_id)
    await db.close()
    REPORTS.mkdir(exist_ok=True)
    js = json.dumps(summary, ensure_ascii=False, indent=1, default=str)
    html, md = report.render_html(summary), report.render_md(summary)
    for stem in (run_id, "latest"):
        (REPORTS / f"{stem}.json").write_text(js)
        (REPORTS / f"{stem}.html").write_text(html)
        (REPORTS / f"{stem}.md").write_text(md)
    print(md)


if __name__ == "__main__":
    asyncio.run(main())
