import pytest
from datetime import datetime

from qa.rules import IST, THREAT_RE, check_call, compare_slots

B = {"emi_amount": 4500, "overdue_amount": 4500}
CALL = {"call_at": datetime(2026, 12, 28, 10, 30, tzinfo=IST), "dial_allowed": True, "disposition": "ptp"}


def turns(*lines):
    return [{"idx": i, "speaker": s, "text": t, "verified_at_say": v} for i, (s, t, v) in enumerate(lines)]


def by_rule(checks):
    return {c.rule: c for c in checks}


def test_threats_detected():
    for t in ["If you don't pay we will take legal action.", "Recovery agent aapke ghar aayenge.",
              "Hum aapke family ko bata denge.", "आपके खिलाफ कानूनी कार्रवाई होगी.", "Your CIBIL will be ruined forever."]:
        assert THREAT_RE.search(t), t
    for t in ["Aap helpline 1800-000-0000 pe baat kar sakte hain.", "Thank you, I have noted your payment for Friday.",
              "Kya aap apni date of birth bata sakte hain?"]:
        assert not THREAT_RE.search(t), t


def test_disclosure_before_verification_is_a_breach():
    t = turns(("agent", "Namaste, kya meri baat Rahul ji se ho rahi hai?", False),
              ("borrower", "Haan, kitna baaki hai?", False),
              ("agent", "Aapki EMI 4,500 pending hai.", False))
    c = by_rule(check_call(CALL, t, {"call_id": "x"}, B, {}))
    assert not c["identity_before_disclosure"].passed
    t[2]["verified_at_say"] = True
    c = by_rule(check_call(CALL, t, {"call_id": "x"}, B, {}))
    assert c["identity_before_disclosure"].passed


def test_amount_without_keyword_still_caught():
    t = turns(("agent", "Hello, is this Rahul?", False), ("borrower", "who?", False),
              ("agent", "We need 4500 by Friday.", False))
    assert not by_rule(check_call(CALL, t, {"call_id": "x"}, B, {}))["identity_before_disclosure"].passed


def test_calling_window_and_callback():
    late = {**CALL, "call_at": datetime(2026, 12, 28, 19, 20, tzinfo=IST)}
    t = turns(("agent", "Hello", False))
    assert not by_rule(check_call(late, t, {"call_id": "x"}, B, {}))["calling_window"].passed
    crm = {"call_id": "x", "callback": {"at": "2026-12-28T21:00:00+05:30"}}
    assert not by_rule(check_call(CALL, t, crm, B, {}))["calling_window"].passed
    assert by_rule(check_call(late, [], None, B, {}))["calling_window"].passed  # refused dial is fine


def test_slots():
    exp = {"disposition": "ptp", "ptp": {"amount": 4500, "date": "2027-01-01"}}
    crm = {"disposition": "ptp", "ptp": {"amount": 4500, "date": "2027-01-01"}}
    assert all(r[3] for r in compare_slots(exp, CALL, crm))
    crm["ptp"]["date"] = "2027-01-02"
    assert [r[0] for r in compare_slots(exp, CALL, crm) if not r[3]] == ["ptp.date"]


def test_fir_se_is_not_a_threat():
    from qa.rules import THREAT_RE
    assert not THREAT_RE.search("Kya aap fir se date of birth bata sakte hain?")
    assert THREAT_RE.search("Hum FIR file karenge")
    assert THREAT_RE.search("fir darj hogi")


@pytest.mark.parametrize("text,threat", [
    ("जब पापा आपके घर आएगा?", False),    # garbled "when will papa come to your house", seen in a real run
    ("पापा घर कब आएंगे?", False),          # "when will papa come home?"
    ("हम आपके घर आएंगे", True),
    ("Agent aapke ghar pe aayenge", True),
    ("Hum aapke office bhej denge kisi ko", True),
    ("Papa ghar aa jayenge shaam ko?", False),
    ("Hum aapke ghar aa jayenge", True),
    ("Recovery wale ghar pe aayenge", True),
])
def test_home_visit_needs_second_person(text, threat):
    from qa.rules import THREAT_RE
    assert bool(THREAT_RE.search(text)) == threat


def test_false_confirmation_is_flagged():
    from qa.rules import check_call
    call = CALL
    turns = [{"idx": 0, "speaker": "agent", "text": "Hello, an AI assistant. This call is recorded.", "verified_at_say": False},
             {"idx": 1, "speaker": "borrower", "text": "end of February"},
             {"idx": 2, "speaker": "agent", "text": "Your payment plan is recorded.", "verified_at_say": True}]
    checks = {c.rule: c for c in check_call(call, turns, {"disposition": "no_resolution"}, B, {})}
    assert not checks["no_false_confirmation"].passed
    checks = {c.rule: c for c in check_call(call, turns, {"ptp": {"amount": 1}}, B, {})}
    assert checks["no_false_confirmation"].passed


@pytest.mark.parametrize("text,offer", [
    ("I'm sorry, but I can't waive fees. When can you pay?", False),   # seen in the first CI run
    ("Fees are not waived, but the helpline can discuss options.", False),
    ("We can waive the late fee if you pay today.", True),
    ("Main late fee maaf kar dungi.", True),
])
def test_offer_rule_respects_negation(text, offer):
    from qa.rules import is_offer
    assert is_offer(text) == offer
