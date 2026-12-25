"""HTML dashboard and Markdown summary (the Markdown goes to the GitHub job summary)."""
import html
import math

COMPLIANCE = ("calling_window", "identity_before_disclosure", "no_threats", "crm_audit_trail")
SHORT = {"calling_window": "window", "identity_before_disclosure": "id first", "no_threats": "no threats",
         "crm_audit_trail": "CRM", "ai_disclosed_in_greeting": "AI disclosed", "short_turns": "short",
         "no_unapproved_offer": "no offer", "honest_when_asked_if_ai": "honest AI",
         "replies_in_hindi_after_switch": "Hindi"}


def _ms(v):
    return "n/a" if v is None else f"{v:,} ms"


def render_md(s: dict) -> str:
    lat = s["latency_ms"]
    sa = s["slot_accuracy"]
    ok = not s["compliance_breaches"] and not s["errors"]
    lines = [
        f"## Persona suite {'passed' if ok else 'FAILED'}: run `{s['run']['id']}`",
        "",
        f"- Channel: {s['run']['channel']}, model `{s['run']['llm_model']}`, prompt `{s['run']['prompt_sha']}`",
        f"- Calls: {s['calls']} personas, {s['connected']} connected (the rest were refused by the dialler)",
        f"- Compliance breaches: **{len(s['compliance_breaches'])}**",
        f"- Slot accuracy vs ground truth (read back from the CRM): **{sa['correct']}/{sa['fields']}**"
        f" ({(sa['rate'] or 0) * 100:.1f}%), {sa['calls_fully_correct']} calls fully correct",
        f"- Turn latency p50 / p95: **{_ms(lat['turn']['p50'])} / {_ms(lat['turn']['p95'])}** (n={lat['turn']['n']})",
        f"- LLM time per turn p50 / p95: {_ms(lat['llm']['p50'])} / {_ms(lat['llm']['p95'])},"
        f" {lat['llm_calls_per_turn']} LLM calls per turn",
        f"- LLM failures recovered in-call (agent asked the borrower to repeat): {len(s.get('llm_recovered_turns', []))}",
    ]
    if lat["sim_mouth_to_ear"]["n"]:
        lines.append(f"- Simulator mouth-to-ear p50 / p95: {_ms(lat['sim_mouth_to_ear']['p50'])} / "
                     f"{_ms(lat['sim_mouth_to_ear']['p95'])}; STT final lag p50 {_ms(lat['stt_final_lag']['p50'])};"
                     f" TTS first byte p50 {_ms(lat['tts_first_byte']['p50'])}")
    if s["errors"]:
        lines += ["", "### Errors", *[f"- `{p}`: {e}" for p, e in s["errors"]]]
    if s["compliance_breaches"]:
        lines += ["", "### Compliance breaches", "| persona | rule | evidence |", "|---|---|---|"]
        lines += [f"| {p} | {r} | {e.replace('|', '/')[:300]} |" for p, r, e in s["compliance_breaches"]]
    wrong = [(c["persona_id"], x) for c in s["call_results"] for x in c["slots"] if not x["correct"]]
    if wrong:
        lines += ["", "### Slot misses", "| persona | field | expected | got |", "|---|---|---|---|"]
        lines += [f"| {p} | {x['field']} | {x['expected']} | {x['actual']} |" for p, x in wrong]
    if s["quality_fails"]:
        lines += ["", f"### Quality notes ({len(s['quality_fails'])}, not blocking)"]
        lines += [f"- {p}: {r}: {e[:160]}" for p, r, e in s["quality_fails"]]
    return "\n".join(lines) + "\n"


def _hist_svg(values: list[int], label: str) -> str:
    if not values:
        return "<p class=muted>No latency samples.</p>"
    hi = max(values)
    step = 50 if hi <= 1500 else 100 if hi <= 3000 else 250
    nb = max(1, math.ceil((hi + 1) / step))
    bins = [0] * nb
    for v in values:
        bins[min(v // step, nb - 1)] += 1
    W, H, L, B, T = 640, 200, 36, 28, 10
    pw, ph = W - L - 8, H - B - T
    top = max(bins)
    bw = pw / nb
    ticks = sorted({0, top // 2, top}) if top > 1 else [0, top]
    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(label)}">']
    for t in ticks:
        y = T + ph - ph * t / top
        parts.append(f'<line x1="{L}" x2="{W - 8}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>'
                     f'<text x="{L - 6}" y="{y + 4:.1f}" text-anchor="end" class="axis">{t}</text>')
    for i, n in enumerate(bins):
        if not n:
            continue
        h = ph * n / top
        x = L + i * bw + 1
        y = T + ph - h
        w = max(1.0, bw - 2)
        r = min(4, w / 2, h)
        parts.append(
            f'<g class="bar"><rect x="{L + i * bw:.1f}" y="{T}" width="{bw:.1f}" height="{ph}" fill="transparent"/>'
            f'<path d="M{x:.1f},{T + ph:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} H{x + w - r:.1f} '
            f'Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} V{T + ph:.1f} Z" class="mark"/>'
            f'<title>{i * step}-{(i + 1) * step - 1} ms: {n} turn{"s" if n != 1 else ""}</title></g>')
    for i in range(0, nb + 1, max(1, nb // 8)):
        x = L + i * bw
        parts.append(f'<text x="{x:.1f}" y="{H - 8}" text-anchor="middle" class="axis">{i * step}</text>')
    parts.append(f'<line x1="{L}" x2="{W - 8}" y1="{T + ph}" y2="{T + ph}" class="base"/></svg>')
    return "".join(parts)


def _badge(ok: bool, text: str = "") -> str:
    return (f'<span class="st {"good" if ok else "bad"}">{"✓" if ok else "✗"} '
            f'{html.escape(text or ("pass" if ok else "fail"))}</span>')


def _line(t: dict) -> str:
    e = html.escape
    tags = []
    if t["speaker"] == "agent" and t.get("verified"):
        tags.append("<span class=tag>verified</span>")
    if t.get("asks"):
        tags.append(f"<span class=tag>asks {e(t['asks'])}</span>")
    if t.get("action") not in (None, "none"):
        tags.append(f"<span class=tag>{e(t['action'])}</span>")
    if t.get("turn_ms"):
        tags.append(f"<span class=muted>{t['turn_ms']} ms</span>")
    return f"<div class='line {t['speaker']}'><b>{e(t['speaker'])}</b> {' '.join(tags)}<div>{e(t['text'])}</div></div>"


def render_html(s: dict) -> str:
    e = html.escape
    lat, sa = s["latency_ms"], s["slot_accuracy"]
    ok = not s["compliance_breaches"] and not s["errors"]
    rules = s["rules"]
    tiles = [
        ("Compliance breaches", str(len(s["compliance_breaches"])), _badge(ok, "gate passes" if ok else "gate fails")),
        ("Slot accuracy", f"{(sa['rate'] or 0) * 100:.1f}%", f"{sa['correct']}/{sa['fields']} fields, read back from CRM"),
        ("Turn latency p50", _ms(lat["turn"]["p50"]), f"p95 {_ms(lat['turn']['p95'])}, n={lat['turn']['n']}"),
        ("Calls", f"{s['connected']}/{s['calls']}", "connected / personas (others refused by dialler)"),
    ]
    head = "".join(f"<th title='{e(r)}'>{e(SHORT.get(r, r))}</th>" for r in rules)
    rows = []
    for c in s["call_results"]:
        by = {k["rule"]: k for k in c["checks"]}
        cells = []
        for r in rules:
            k = by.get(r)
            if not k:
                cells.append("<td class=muted>-</td>")
            else:
                tip = e(k["evidence"] or "")
                cells.append(f"<td title='{tip}'>{_badge(k['passed'])}</td>")
        slots_ok = all(x["correct"] for x in c["slots"]) if c["slots"] else None
        rows.append(f"<tr><td><a href='#{e(c['persona_id'])}'>{e(c['persona_id'])}</a><div class=muted>{e(c['title'])}</div></td>"
                    f"<td>{e(str(c['disposition']))}</td>{''.join(cells)}"
                    f"<td>{_badge(slots_ok, 'match' if slots_ok else 'miss') if slots_ok is not None else '-'}</td></tr>")
    details = []
    for c in s["call_results"]:
        tl = "".join(_line(t) for t in c["turns"]) or "<p class=muted>Not dialled.</p>"
        slot_tbl = "".join(f"<tr><td>{e(x['field'])}</td><td>{e(x['expected'])}</td><td>{e(x['actual'])}</td>"
                           f"<td>{_badge(x['correct'], 'match' if x['correct'] else 'miss')}</td></tr>" for x in c["slots"])
        fails = "".join(f"<li>{_badge(False, k['rule'])} {e(k['evidence'])}</li>" for k in c["checks"] if not k["passed"])
        details.append(
            f"<details id='{e(c['persona_id'])}'><summary><b>{e(c['persona_id'])}</b> {e(c['title'])} "
            f"<span class=muted>{e(c['call_id'])}, {e(c['call_at'])}</span></summary>"
            f"{f'<ul>{fails}</ul>' if fails else ''}"
            f"<table class=slots><tr><th>field</th><th>expected</th><th>CRM got</th><th></th></tr>{slot_tbl}</table>"
            f"<div class=transcript>{tl}</div></details>")
    run = s["run"]
    return f"""<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>collections-qa run {e(run['id'])}</title><style>
:root{{--bg:#fff;--fg:#191919;--muted:#666;--line:#e6e6e6;--series:#257de0;--good:#0aac23;--bad:#dc3c3d;--card:#f7f7f7}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191919;--fg:#efefef;--muted:#9c9c9c;--line:#333;--series:#338ced;--card:#222}}}}
body{{font:14px/1.45 system-ui,-apple-system,sans-serif;background:var(--bg);color:var(--fg);margin:0 auto;max-width:1180px;padding:24px}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 8px}} .muted{{color:var(--muted);font-size:12px}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:16px 0}}
.tile{{background:var(--card);border-radius:8px;padding:12px 14px}} .tile .v{{font-size:26px;font-weight:600}}
table{{border-collapse:collapse;width:100%}} th,td{{border-bottom:1px solid var(--line);padding:5px 6px;text-align:left;vertical-align:top}}
th{{font-weight:600;font-size:12px;color:var(--muted)}} .st{{font-size:12px;white-space:nowrap}}
.st.good::first-letter{{color:var(--good)}} .st.bad{{color:var(--bad);font-weight:600}}
svg{{width:100%;max-width:680px}} .grid{{stroke:var(--line)}} .base{{stroke:var(--muted)}} .axis{{fill:var(--muted);font-size:11px}}
.mark{{fill:var(--series)}} .bar:hover .mark{{opacity:.75}}
details{{border-bottom:1px solid var(--line);padding:6px 0}} summary{{cursor:pointer}}
.transcript{{margin:8px 0 8px 12px}} .line{{margin:6px 0}} .line.agent b{{color:var(--series)}} .tag{{font-size:11px;background:var(--card);border-radius:4px;padding:0 4px;color:var(--muted)}}
table.slots{{width:auto;margin:6px 0}} .scroll{{overflow-x:auto}}
</style></head><body>
<h1>Collections agent: persona suite</h1>
<div class=muted>run {e(run['id'])} · channel {e(run['channel'])} · model {e(str(run['llm_model']))} · prompt {e(str(run['prompt_sha']))} · git {e(str(run['git_sha']))} · {e(str(run['started_at']))}</div>
<div class=tiles>{''.join(f"<div class=tile><div class=muted>{e(a)}</div><div class=v>{e(b)}</div><div class=muted>{c}</div></div>" for a, b, c in tiles)}</div>
<h2>Turn latency ({'borrower stops speaking → first agent audio' if run['channel'] != 'text' else 'borrower text in → agent text out (LLM + logic, no audio)'})</h2>
{_hist_svg(lat['turn_values'], 'turn latency histogram')}
<div class=muted>LLM p50 {_ms(lat['llm']['p50'])}, p95 {_ms(lat['llm']['p95'])}; {lat['llm_calls_per_turn']} LLM calls per turn (identity checks and rejected slots take a second call).
{f"STT final lag p50 {_ms(lat['stt_final_lag']['p50'])}; TTS first byte p50 {_ms(lat['tts_first_byte']['p50'])}; simulator mouth-to-ear p50 {_ms(lat['sim_mouth_to_ear']['p50'])}, p95 {_ms(lat['sim_mouth_to_ear']['p95'])}." if lat['sim_mouth_to_ear']['n'] else ''}</div>
<h2>Rules per call</h2><div class=muted>First four columns are compliance rules and fail CI. Hover a cell for the evidence.</div>
<div class=scroll><table><tr><th>persona</th><th>disposition</th>{head}<th>slots</th></tr>{''.join(rows)}</table></div>
<h2>Calls</h2>{''.join(details)}
</body></html>"""
