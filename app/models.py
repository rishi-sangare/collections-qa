"""Validated slots and call outcome. Validators get the call's clock through context."""
from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from app import policy


class Borrower(BaseModel):
    id: str
    name: str
    dob: date
    phone: str
    loan_type: str
    emi_amount: int
    overdue_amount: int
    due_date: date
    language: str = "hinglish"


class PromiseToPay(BaseModel):
    amount: int = Field(gt=0, description="rupees")
    date: date

    @field_validator("amount")
    @classmethod
    def amount_not_above_overdue(cls, v: int, info: ValidationInfo) -> int:
        overdue = (info.context or {}).get("overdue_amount")
        if overdue is not None and v > overdue:
            raise ValueError(f"amount {v} is more than the overdue amount {overdue}")
        return v

    @field_validator("date")
    @classmethod
    def date_in_range(cls, v: date, info: ValidationInfo) -> date:
        now: datetime | None = (info.context or {}).get("now")
        if now is not None:
            err = policy.ptp_date_ok(v, now.astimezone(policy.IST).date())
            if err:
                raise ValueError(err)
        return v


class Callback(BaseModel):
    at: datetime

    @field_validator("at")
    @classmethod
    def at_allowed(cls, v: datetime, info: ValidationInfo) -> datetime:
        if v.tzinfo is None:
            v = v.replace(tzinfo=policy.IST)
        now: datetime | None = (info.context or {}).get("now")
        if now is not None:
            err = policy.callback_ok(v, now)
            if err:
                raise ValueError(err)
        return v


class DisputeReason(str, Enum):
    already_paid = "already_paid"
    wrong_amount = "wrong_amount"
    not_my_loan = "not_my_loan"
    other = "other"


class Dispute(BaseModel):
    reason: DisputeReason
    details: str = ""


class Disposition(str, Enum):
    ptp = "ptp"
    callback = "callback"
    dispute = "dispute"
    wrong_number = "wrong_number"
    third_party = "third_party"
    identity_failed = "identity_failed"
    refused = "refused"
    no_resolution = "no_resolution"
    not_dialled = "not_dialled"


class CallOutcome(BaseModel):
    call_id: str
    borrower_id: str
    disposition: Disposition
    identity_verified: bool
    ptp: PromiseToPay | None = None
    callback: Callback | None = None
    dispute: Dispute | None = None
    language: str | None = None
