"""Runtime check on every line before it is spoken.

The QA suite (qa/rules.py) checks recorded calls with its own, separate lexicon. This module is the
first line: before identity is verified the agent may not mention the loan, the EMI, an amount or
a due date, so a line that does is sent back to the LLM instead of being spoken.
"""
import re

PRE_VERIFICATION_RE = re.compile(
    r"\b(emi|loan|overdue|outstanding|dues|installment|instalment|kisht|bakaya|karz|karza|qarz|udhaar|"
    r"rupees|rupaye|rs\.?)\b|₹|ईएमआई|लोन|बकाया|किस्त|किश्त|रुपये|रुपए|ऋण|कर्ज|क़र्ज़|कर्ज़|उधार",
    re.IGNORECASE)


def pre_verification_leak(say: str, amounts: list[int]) -> str | None:
    """Return the offending word or amount, or None if the line is safe to speak unverified."""
    if m := PRE_VERIFICATION_RE.search(say):
        return m.group(0)
    digits = say.replace(",", "")
    for a in amounts:
        if re.search(rf"(?<!\d){a}(?!\d)", digits):
            return str(a)
    return None
