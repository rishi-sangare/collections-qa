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
