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
        {"say": "", "action": "check_dob", "slots": {"dob": "1990-08-15"}},
        {"say": "Aapki EMI Rs 4,500 overdue hai. Kab tak bhar paayenge?", "asks": "payment_plan", "action": "none"},
    ]
    s = session(llm_replies)
    s.greeting()
    await s.handle("Haan main Rahul.")
    assert "4,500" not in s.llm.seen[0][0]["content"]
    r = await s.handle("15 August 1990")
    assert s.verified and r.verified_at_say and r.llm_calls == 2
    assert "4,500" not in s.llm.seen[1][0]["content"]       # extraction call still blind
    assert "4,500" in s.llm.seen[2][0]["content"]           # follow-up sees the amount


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
