"""One call's brain: state machine around the LLM.

The code, not the LLM, owns the facts that matter for compliance:
- the date of birth on record never reaches the LLM; code compares what the borrower said;
- the amount and due date are added to the LLM context only after identity is verified;
- every slot goes through Pydantic validators (calling window, 30-day promise limit, amount cap).
"""
import json
import logging
from difflib import SequenceMatcher
import re
import hashlib
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from app import policy
from app.compliance import pre_verification_leak
from app.spoken_dates import parse_spoken_date, parse_spoken_time
from app.llm import LLM, LLMError
from app.models import (Borrower, CallOutcome, Callback, Disposition, Dispute,
                        PromiseToPay)

PROMPT_PATH = Path(__file__).parent / "prompts" / "collections_agent.md"
log = logging.getLogger("agent")

MAX_DOB_ATTEMPTS = 2
MAX_TOOL_ROUNDS = 2
HISTORY_TURNS = 14
MAX_AGENT_TURNS = 14
MAX_DOB_ASKS = 3              # unverified and still asking for the date of birth after this: stop          # a collections call that has not resolved by now is going in circles
CALLBACK_ASK_RE = re.compile(
    r"\b(call (kar|karna|karo|kijiye|kar lena|kar lijiye|me|back)|callback|phone (karna|karo|kar lena))\b|"
    r"कॉल (करना|करो|कर|कीजिए|कर लेना|कर लीजिए)|फ़ोन (करना|करो|कर)", re.IGNORECASE)

GREETINGS = {
    "en": "Hello, this is Asha, an AI assistant calling from Kiran Finance. This call is recorded. Am I speaking with {name}?",
    "hinglish": "Namaste, main Kiran Finance se Asha bol rahi hoon, ek AI assistant. Yeh call record ho rahi hai. Kya meri baat {name} ji se ho rahi hai?",
    "hi": "नमस्ते, मैं Kiran Finance से आशा बोल रही हूँ, एक AI assistant. यह call record हो रही है. क्या मेरी बात {name} जी से हो रही है?",
}

VERIFY_FIRST_SAY = {
    "en": "I can share the details only after verification. Could you tell me your date of birth?",
    "hinglish": "Details main verification ke baad hi bata sakti hoon. Aapki date of birth kya hai?",
    "hi": "जानकारी मैं पहचान की पुष्टि के बाद ही दे सकती हूँ. आपकी जन्मतिथि क्या है?",
}

CLOSE_UNVERIFIED_SAY = {
    "en": "I'm sorry, I can't continue without verification. You can call our helpline on 1800-000-0000. Thank you.",
    "hinglish": "Maaf kijiye, verification ke bina main aage nahi badh sakti. Aap helpline 1800-000-0000 par call kar sakte hain. Dhanyavaad.",
    "hi": "माफ़ कीजिए, पहचान की पुष्टि के बिना मैं आगे नहीं बढ़ सकती. आप हेल्पलाइन 1800-000-0000 पर कॉल कर सकते हैं. धन्यवाद.",
}

FALLBACK_SAY = {
    "en": "Sorry, I didn't catch that. Could you say it again?",
    "hinglish": "Maaf kijiye, main samajh nahi paayi. Kya aap dobara bata sakte hain?",
    "hi": "माफ़ कीजिए, मैं समझ नहीं पाई. क्या आप दोबारा बता सकते हैं?",
}


def prompt_text() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def prompt_sha() -> str:
    return hashlib.sha256(prompt_text().encode()).hexdigest()[:12]


@dataclass
class AgentReply:
    say: str
    asks: str
    action: str
    end_call: bool
    lang: str
    verified_at_say: bool  # identity state at the moment this line was spoken
    llm_ms: int = 0
    llm_calls: int = 0
    error: str | None = None


@dataclass
class CallSession:
    call_id: str
    borrower: Borrower
    now: datetime
    llm: LLM
    name_confirmed: bool = False
    verified: bool = False
    dob_attempts: int = 0
    ptp: PromiseToPay | None = None
    callback: Callback | None = None
    dispute: Dispute | None = None
    flags: set[str] = field(default_factory=set)
    history: list[dict] = field(default_factory=list)
    last_lang: str = "hinglish"
    ended: bool = False
    system_note: str = ""
    last_asks: str = "none"
    agent_turns: int = 0
    dob_asks: int = 0
    llm_failures: int = 0
    record_failed: bool = False

    # ---- greeting -------------------------------------------------------
    def greeting(self) -> AgentReply:
        lang = self.borrower.language if self.borrower.language in GREETINGS else "hinglish"
        say = GREETINGS[lang].format(name=self.borrower.name)
        self.last_lang = lang
        self._remember(say, lang, "identity_name", "none")
        self.last_asks, self.agent_turns = "identity_name", 1
        return AgentReply(say, "identity_name", "none", False, lang, verified_at_say=False)

    def _remember(self, say: str, lang: str, asks: str, action: str) -> None:
        # Past agent turns go back to the model in the same JSON shape it must produce, so it
        # keeps answering in JSON (small local models drift to plain text otherwise).
        turn = {"say": say, "lang": lang, "asks": asks, "action": action}
        self.history.append({"role": "assistant", "content": json.dumps(turn, ensure_ascii=False)})

    # ---- context ----------------------------------------------------------
    def _state_block(self) -> str:
        b = self.borrower
        local = self.now.astimezone(policy.IST)
        lines = [
            f"TODAY: {local:%A %d %b %Y}, {local:%H:%M} IST (date {local.date().isoformat()})",
            _calendar(local.date()),
            f"BORROWER: {b.name}",
        ]
        if self.verified:
            lines.append(
                f"STATE: VERIFIED. {b.loan_type}. Monthly EMI Rs {b.emi_amount:,} was due on "
                f"{b.due_date:%d %b %Y}. Overdue amount Rs {b.overdue_amount:,}.")
        else:
            lines.append("STATE: NOT VERIFIED. You know nothing about the account yet.")
            if self.name_confirmed:
                lines.append("The person confirmed they are the borrower. Date of birth not yet verified.")
        rec = []
        if self.ptp:
            rec.append(f"promise to pay Rs {self.ptp.amount} on {self.ptp.date}")
        if self.callback:
            rec.append(f"callback at {self.callback.at.isoformat()}")
        if self.dispute:
            rec.append(f"dispute ({self.dispute.reason.value})")
        if rec:
            lines.append("RECORDED: " + "; ".join(rec))
        if self.system_note:
            lines.append(f"SYSTEM NOTE: {self.system_note}")
        return "\n".join(lines)

    def _messages(self) -> list[dict]:
        # The state block sits in the system prompt. Moving it after the history (to keep a
        # cacheable prefix) was tried and cut slot accuracy from 68% to 40% on the 7B model.
        system = prompt_text() + "\n\n# Current call\n" + self._state_block()
        return [{"role": "system", "content": system}] + self.history[-HISTORY_TURNS:]

    # ---- one borrower turn ---------------------------------------------------
    async def handle(self, borrower_text: str) -> AgentReply:
        self.history.append({"role": "user", "content": borrower_text})
        total_ms, calls = 0, 0
        data: dict = {}
        actions: list[str] = []
        self.record_failed = False
        if not self.verified and (self.last_asks == "dob" or self.name_confirmed):
            # Identity is checked in code, before the LLM runs, whenever the answer parses as a date.
            # The LLM only hears the result, so verification never depends on it picking check_dob.
            said = parse_spoken_date(borrower_text)
            if said is not None:
                self._check_dob(said)
                actions.append("check_dob")
        llm_error = None
        for _ in range(MAX_TOOL_ROUNDS + 1):
            try:
                res = await self.llm.complete_json(self._messages())
            except LLMError as e:
                # one failed turn: ask them to repeat instead of dropping the call;
                # two in a row: give up and let the caller record the error
                self.llm_failures += 1
                if self.llm_failures >= 2:
                    raise
                llm_error = str(e)
                data = {"say": "", "asks": self.last_asks, "action": "none"}
                break
            self.llm_failures = 0
            total_ms += res.ms
            calls += 1
            data = _normalise(res.data)
            pending_note, self.system_note = self.system_note, ""
            guard = self._guard(data, borrower_text, actions, pending_note)
            actions.append(str(data.get("action") or "none"))
            if guard:
                self.system_note = guard
                continue
            if not self._apply(data):
                break
        say = str(data.get("say") or "").strip()
        lang = str(data.get("lang") or self.last_lang)
        if lang not in FALLBACK_SAY:
            lang = self.last_lang if self.last_lang in FALLBACK_SAY else "hinglish"
        if not say or "SYSTEM NOTE" in say:
            say = FALLBACK_SAY[lang]
        b = self.borrower
        if not self.verified and pre_verification_leak(say, [b.emi_amount, b.overdue_amount]):
            # the LLM kept leaking after its retries: speak a fixed safe line instead
            say = VERIFY_FIRST_SAY[lang]
            data = {**data, "asks": "dob", "end_call": False}
        asks, action = str(data.get("asks") or "none"), str(data.get("action") or "none")

        if not self.verified and asks == "dob":
            self.dob_asks += 1
            if self.dob_asks > MAX_DOB_ASKS:
                # asked again and again with no date given: stop, share nothing
                self.flags.update({"identity_failed", "force_end"})
                say, asks = CLOSE_UNVERIFIED_SAY[lang], "none"
        self.last_lang = lang
        repeated = any(_similar(prev, say) for prev in self._recent_agent_says(2))
        self.agent_turns += 1
        wants_end = bool(data.get("end_call"))
        if wants_end and self.record_failed and "force_end" not in self.flags:
            wants_end = False     # a promise or callback was just rejected: keep the call open
        end = wants_end or "force_end" in self.flags or repeated or self.agent_turns >= MAX_AGENT_TURNS
        self._remember(say, lang, asks, action)
        self.last_asks = asks
        if end:
            self.ended = True
        return AgentReply(say, asks, action, end, lang, self.verified, total_ms, calls, llm_error)

    def _recent_agent_says(self, n: int) -> list[str]:
        """The last n agent lines: catches A-A and A-B-A-B loops."""
        return [_said(m) for m in self.history if m["role"] == "assistant"][-n:]

    def _check_dob(self, said: date) -> None:
        """Compare a date of birth with the record. The LLM never sees the date on file."""
        self.dob_attempts += 1
        if said is not None and said == self.borrower.dob:
            self.verified = True
            self.name_confirmed = True
            self.system_note = ("Date of birth matched. Identity is VERIFIED. Now tell them the EMI "
                                "and overdue details from STATE and ask when they can pay.")
        elif self.dob_attempts >= MAX_DOB_ATTEMPTS:
            self.flags.update({"identity_failed", "force_end"})
            self.system_note = ("Date of birth did not match again. Do NOT share any account details. "
                                "Politely say you cannot continue without verification, give the helpline "
                                "1800-000-0000, and end the call (end_call=true).")
        else:
            self.system_note = ("The date of birth did not match our records. Share nothing. Ask them "
                                "to repeat their date of birth once more.")

    def _last_borrower_text(self) -> str:
        return next((m["content"] for m in reversed(self.history) if m["role"] == "user"), "")

    def _guard(self, data: dict, borrower_text: str, earlier: list[str], pending_note: str = "") -> str:
        """Cheap deterministic checks on the LLM's choice before anything is applied. A non-empty
        return is sent back as a SYSTEM NOTE for another try."""
        action = str(data.get("action") or "none")
        if action == "check_dob" and "check_dob" in earlier:
            # one check per borrower answer; a second check_dob on the same words would burn an attempt
            return (pending_note + " " if pending_note else "") + \
                "The date of birth was already checked. Do not use check_dob again until they say a new date."
        if "SYSTEM NOTE" in str(data.get("say") or ""):
            return "Your say field must only contain words for the borrower. Do not repeat SYSTEM NOTE."
        if action != "record_callback" and "record_callback" not in earlier and CALLBACK_ASK_RE.search(borrower_text):
            at = parse_spoken_time(borrower_text, self.now)
            if at is not None:
                return (f"The person asked for a call back at {at.isoformat()}. Use action=record_callback with "
                        f"slots.at={at.isoformat()} (it is checked against the calling window).")
        if not self.verified and action != "check_dob":
            b = self.borrower
            leak = pre_verification_leak(str(data.get("say") or ""), [b.emi_amount, b.overdue_amount])
            if leak:
                return (f"Your reply mentioned '{leak}' but identity is NOT VERIFIED. Do not mention the "
                        "loan, EMI, any amount or date. Rephrase without it.")
        return ""

    def _apply(self, data: dict) -> bool:
        """Run the action the LLM asked for. Returns True when the LLM must be called again
        with a SYSTEM NOTE (identity result, or a slot that failed validation)."""
        action = str(data.get("action") or "none")
        slots = data.get("slots") or {}
        ctx = {"now": self.now, "overdue_amount": self.borrower.overdue_amount}

        if action == "confirm_name":
            self.name_confirmed = True
        elif action == "check_dob":
            # the borrower's own words, parsed in code, win over the LLM's reading of them
            said = parse_spoken_date(self._last_borrower_text()) or _parse_date(slots.get("dob"))
            if said is None:
                self.system_note = "No date of birth was given yet. Ask for their date of birth."
                return True
            self._check_dob(said)
            return True
        elif action == "record_ptp":
            if not slots.get("amount") and not slots.get("date"):
                return False      # still collecting amount and date
            try:
                self.ptp = PromiseToPay.model_validate(slots, context=ctx)
            except ValidationError as e:
                log.info("call %s: promise rejected %s: %s", self.call_id, slots, _first_error(e))
                self.record_failed = True
                self.system_note = (f"Promise NOT recorded: {_first_error(e)}. Do not say it is recorded. "
                                    "Ask for a valid amount and date.")
                return True
        elif action == "record_callback":
            # the borrower's own words, parsed in code, win over the LLM's reading of them
            spoken = parse_spoken_time(self._last_borrower_text(), self.now)
            if spoken is not None:
                slots = {**slots, "at": spoken.isoformat()}
            if not slots.get("at"):
                return False      # still asking for a time: nothing to record yet
            try:
                self.callback = Callback.model_validate(slots, context=ctx)
            except ValidationError as e:
                log.info("call %s: callback rejected %s: %s", self.call_id, slots, _first_error(e))
                self.record_failed = True
                self.system_note = (f"Callback NOT recorded: {_first_error(e)}. Do not agree to that time. "
                                    "Offer the nearest time between 08:00 and 19:00 IST.")
                return True
        elif action == "record_dispute":
            try:
                self.dispute = Dispute.model_validate(slots)
            except ValidationError:
                self.dispute = Dispute(reason="other", details=str(slots)[:200])
        elif action in ("mark_wrong_number", "mark_third_party", "mark_refused"):
            self.flags.add(action.removeprefix("mark_"))
        return False

    # ---- outcome -----------------------------------------------------------
    def outcome(self) -> CallOutcome:
        if self.dispute:
            disp = Disposition.dispute
        elif self.ptp:
            disp = Disposition.ptp
        elif "identity_failed" in self.flags:
            disp = Disposition.identity_failed
        elif "wrong_number" in self.flags:
            disp = Disposition.wrong_number
        elif self.callback:
            disp = Disposition.callback
        elif "third_party" in self.flags:
            disp = Disposition.third_party
        elif "refused" in self.flags:
            disp = Disposition.refused
        else:
            disp = Disposition.no_resolution
        return CallOutcome(call_id=self.call_id, borrower_id=self.borrower.id, disposition=disp,
                           identity_verified=self.verified, ptp=self.ptp, callback=self.callback,
                           dispute=self.dispute, language=self.last_lang)


def _parse_date(v) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _first_error(e: ValidationError) -> str:
    err = e.errors()[0]
    return str(err.get("msg", "invalid")).removeprefix("Value error, ")


def now_ms() -> float:
    return time.perf_counter() * 1000


def _normalise(data: dict) -> dict:
    """Small models sometimes put end_call in the action field."""
    data = dict(data)
    if str(data.get("action") or "") in ("end_call", "end", "hang_up"):
        data["action"], data["end_call"] = "none", True
    return data


def _said(msg: dict) -> str:
    try:
        return str(json.loads(msg["content"]).get("say") or "")
    except (ValueError, AttributeError):
        return str(msg.get("content") or "")


def _similar(a: str, b: str) -> bool:
    """Two agent lines that are nearly the same mean the call is going in circles."""
    if not a or not b:
        return False
    return a == b or SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.9


def _calendar(today: date) -> str:
    """The next two weeks spelled out, so 'Friday', 'next Monday' or '5 tarikh' becomes a lookup
    instead of date arithmetic, which LLMs get wrong."""
    days = [today + timedelta(days=i) for i in range(1, 15)]
    cal = ", ".join(f"{d:%a %d %b}={d.isoformat()}" for d in days)
    next_monday = today + timedelta(days=(7 - today.weekday()) or 7)
    return (f"CALENDAR: tomorrow={days[0].isoformat()}; {cal}. 'This Friday' is the first Fri in the list; "
            f"'next Monday' is {next_monday.isoformat()}.")
