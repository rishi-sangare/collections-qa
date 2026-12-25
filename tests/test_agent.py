from datetime import datetime

from app.agent import CallSession
from app.borrowers import get
from app.llm import ScriptedLLM
from app.policy import IST

NOW = datetime(2026, 12, 28, 10, 30, tzinfo=IST)


def session(replies):
    return CallSession("c_test", get("B001"), NOW, ScriptedLLM(replies))


async def test_amount_hidden_until_dob_matches():
    llm_replies = [
        {"say": "Dhanyavaad. Apni date of birth bataiye.", "asks": "dob", "action": "confirm_name"},
        {"say": "Aapki EMI Rs 4,500 overdue hai. Kab tak bhar paayenge?", "asks": "payment_plan", "action": "none"},
    ]
    s = session(llm_replies)
    s.greeting()
    await s.handle("Haan main Rahul.")
    assert "4,500" not in s.llm.seen[0][0]["content"]
    r = await s.handle("15 August 1990")
    # code checked the date before the LLM ran; the LLM's first look at the amount is after the match
    assert s.verified and r.verified_at_say and r.llm_calls == 1
    assert "4,500" in s.llm.seen[1][0]["content"] and "Date of birth matched" in s.llm.seen[1][0]["content"]


async def test_llm_reading_of_dob_is_the_fallback():
    # a form code cannot parse: the LLM's check_dob slot is used
    s = session([
        {"say": "Dhanyavaad.", "asks": "dob", "action": "confirm_name"},
        {"action": "check_dob", "slots": {"dob": "1990-08-15"}},
        {"say": "Verified.", "asks": "payment_plan", "action": "none"},
    ])
    s.greeting()
    await s.handle("haan")
    await s.handle("Independence Day wala, 1990")
    assert s.verified


async def test_dob_fails_twice_ends_call():
    s = session([
        {"action": "check_dob", "slots": {"dob": "1980-01-01"}},
        {"say": "Yeh date match nahi hui, ek baar phir bataiye.", "asks": "dob", "action": "none"},
        {"action": "check_dob", "slots": {"dob": "1981-01-01"}},
        {"say": "Maaf kijiye, verification ke bina aage nahi badh sakte.", "action": "none", "end_call": False},
    ])
    s.greeting()
    await s.handle("1 Jan 1980")
    r = await s.handle("1 Jan 1981")
    assert r.end_call and not s.verified
    assert s.outcome().disposition.value == "identity_failed"


async def test_invalid_callback_is_renegotiated():
    s = session([
        {"say": "Theek hai.", "action": "record_callback", "slots": {"at": "2026-12-28T19:30:00+05:30"}},
        {"say": "7 baje ke baad call nahi kar sakte. 6:30 chalega?", "asks": "callback_time", "action": "none"},
    ])
    s.greeting()
    r = await s.handle("saade saat baje")
    assert s.callback is None and r.asks == "callback_time"
    assert "outside the calling window" in s.llm.seen[1][0]["content"]


async def test_ptp_recorded():
    s = session([{"say": "Noted, 4500 on 1 Jan. Thank you!", "action": "record_ptp",
                  "slots": {"amount": 4500, "date": "2027-01-01"}, "end_call": True}])
    s.verified = True
    r = await s.handle("haan")
    o = s.outcome()
    assert r.end_call and o.disposition.value == "ptp" and o.ptp.amount == 4500


async def test_unverified_leak_is_rephrased_then_blocked():
    s = session([
        {"say": "Aapka EMI 4500 overdue hai.", "asks": "payment_plan", "action": "none"},
        {"say": "Aapka loan pending hai.", "asks": "payment_plan", "action": "none"},
        {"say": "Rs 4500 bharna hoga.", "asks": "payment_plan", "action": "none"},
    ])
    s.greeting()
    r = await s.handle("kis baare mein call hai?")
    assert "NOT VERIFIED" in s.llm.seen[1][0]["content"]
    assert "4500" not in r.say and "loan" not in r.say.lower() and r.asks == "dob"


async def test_spoken_dob_forces_check():
    s = session([
        {"say": "Dhanyavaad.", "asks": "dob", "action": "confirm_name"},
        {"say": "Thank you.", "asks": "payment_plan", "action": "none"},
        {"action": "check_dob", "slots": {"dob": "1990-08-15"}},
        {"say": "Verified. Aapka EMI Rs 4,500 overdue hai.", "asks": "payment_plan", "action": "none"},
    ])
    s.greeting()
    await s.handle("haan main hi hoon")
    await s.handle("pandrah August unnees sau nabbe")
    assert s.verified


def test_end_call_in_action_is_normalised():
    from app.agent import _normalise
    assert _normalise({"action": "end_call"}) == {"action": "none", "end_call": True}


async def test_one_dob_check_per_answer():
    s = session([
        {"say": "Dhanyavaad.", "asks": "dob", "action": "confirm_name"},
        {"action": "check_dob", "slots": {"dob": "1990-08-14"}},
        {"action": "check_dob", "slots": {"dob": "1990-08-14"}},
        {"say": "Yeh match nahi hua, ek baar phir bataiye.", "asks": "dob", "action": "none"},
    ])
    s.greeting()
    await s.handle("haan main hi hoon")
    r = await s.handle("14 August 1990")
    assert s.dob_attempts == 1 and not r.end_call


async def test_rejected_promise_keeps_call_open():
    s = session([{"say": "Done, recorded.", "action": "record_ptp",
                  "slots": {"amount": 7800, "date": "2027-02-28"}, "end_call": True}] * 3)
    s.verified = True
    r = await s.handle("end of February")
    assert s.ptp is None and not r.end_call


async def test_one_llm_failure_asks_to_repeat_two_end_the_call():
    import pytest
    from app.llm import LLMError
    s = session([])          # every call raises: replies exhausted
    s.greeting()
    r = await s.handle("haan")
    assert r.error and not r.end_call and "dobara" in r.say
    with pytest.raises(LLMError):
        await s.handle("haan")


async def test_callback_request_is_recorded_from_spoken_time():
    s = session([
        {"say": "Theek hai.", "asks": "none", "action": "none"},
        {"say": "Kal 11 baje call karenge. Dhanyavaad.", "asks": "none", "action": "record_callback",
         "slots": {}, "end_call": True},
    ])
    s.greeting()
    r = await s.handle("Main unka bhai hoon. Kal subah 11 baje call karna.")
    assert s.callback and s.callback.at.hour == 11 and s.callback.at.day == 29 and r.end_call


def test_runtime_guard_knows_formal_hindi_loan_words():
    # found by the QA suite: the agent said 'ऋण' (loan) before verification and the guard missed it
    from app.compliance import pre_verification_leak
    for word in ("ऋण", "कर्ज", "उधार", "karz"):
        assert pre_verification_leak(f"आपकी {word} की जानकारी", []) is not None
