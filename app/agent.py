"""One call's brain: state machine around the LLM.

The code, not the LLM, owns the facts that matter for compliance:
- the date of birth on record never reaches the LLM; code compares what the borrower said;
- the amount and due date are added to the LLM context only after identity is verified;
- every slot goes through Pydantic validators (calling window, 30-day promise limit, amount cap).
"""
import hashlib
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from pydantic import ValidationError

from app import policy
from app.llm import LLM
from app.models import (Borrower, CallOutcome, Callback, Disposition, Dispute,
                        PromiseToPay)

PROMPT_PATH = Path(__file__).parent / "prompts" / "collections_agent.md"
MAX_DOB_ATTEMPTS = 2
MAX_TOOL_ROUNDS = 2
HISTORY_TURNS = 14

GREETINGS = {
    "en": "Hello, this is Asha, an AI assistant calling from Kiran Finance. This call is recorded. Am I speaking with {name}?",
    "hinglish": "Namaste, main Kiran Finance se Asha bol rahi hoon, ek AI assistant. Yeh call record ho rahi hai. Kya meri baat {name} ji se ho rahi hai?",
    "hi": "नमस्ते, मैं Kiran Finance से आशा बोल रही हूँ, एक AI assistant. यह call record हो रही है. क्या मेरी बात {name} जी से हो रही है?",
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

    # ---- greeting -------------------------------------------------------
    def greeting(self) -> AgentReply:
        lang = self.borrower.language if self.borrower.language in GREETINGS else "hinglish"
        say = GREETINGS[lang].format(name=self.borrower.name)
        self.last_lang = lang
        self.history.append({"role": "assistant", "content": say})
        return AgentReply(say, "identity_name", "none", False, lang, verified_at_say=False)

    # ---- context ----------------------------------------------------------
    def _state_block(self) -> str:
        b = self.borrower
        local = self.now.astimezone(policy.IST)
        lines = [
            f"TODAY: {local:%A %d %b %Y}, {local:%H:%M} IST (date {local.date().isoformat()})",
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
        system = prompt_text() + "\n\n# Current call\n" + self._state_block()
        return [{"role": "system", "content": system}] + self.history[-HISTORY_TURNS:]

    # ---- one borrower turn ---------------------------------------------------
    async def handle(self, borrower_text: str) -> AgentReply:
        self.history.append({"role": "user", "content": borrower_text})
        total_ms, calls = 0, 0
        data: dict = {}
        for _ in range(MAX_TOOL_ROUNDS + 1):
            res = await self.llm.complete_json(self._messages())
            total_ms += res.ms
            calls += 1
            data = res.data
            self.system_note = ""
            needs_followup = self._apply(data)
            if not needs_followup:
                break
        say = str(data.get("say") or "").strip()
        lang = str(data.get("lang") or self.last_lang)
        if not say:
            say = FALLBACK_SAY.get(lang, FALLBACK_SAY["hinglish"])
        self.last_lang = lang
        end = bool(data.get("end_call")) or "force_end" in self.flags
        self.history.append({"role": "assistant", "content": say})
        if end:
            self.ended = True
        return AgentReply(say, str(data.get("asks") or "none"), str(data.get("action") or "none"),
                          end, lang, self.verified, total_ms, calls)

    def _apply(self, data: dict) -> bool:
        """Run the action the LLM asked for. Returns True when the LLM must be called again
        with a SYSTEM NOTE (identity result, or a slot that failed validation)."""
        action = str(data.get("action") or "none")
        slots = data.get("slots") or {}
        ctx = {"now": self.now, "overdue_amount": self.borrower.overdue_amount}

        if action == "confirm_name":
            self.name_confirmed = True
        elif action == "check_dob":
            said = _parse_date(slots.get("dob"))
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
            return True
        elif action == "record_ptp":
            try:
                self.ptp = PromiseToPay.model_validate(slots, context=ctx)
            except ValidationError as e:
                self.system_note = f"Promise NOT recorded: {_first_error(e)}. Ask for a valid amount/date."
                return True
        elif action == "record_callback":
            try:
                self.callback = Callback.model_validate(slots, context=ctx)
            except ValidationError as e:
                self.system_note = (f"Callback NOT recorded: {_first_error(e)}. Offer a time between "
                                    "08:00 and 19:00 IST.")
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
