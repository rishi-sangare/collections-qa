from functools import lru_cache
from pathlib import Path

import yaml

from app.models import Borrower

PATH = Path(__file__).parent.parent / "data" / "borrowers.yaml"


@lru_cache
def all_borrowers() -> dict[str, Borrower]:
    rows = yaml.safe_load(PATH.read_text(encoding="utf-8"))
    return {r["id"]: Borrower(**r) for r in rows}


def get(borrower_id: str) -> Borrower:
    return all_borrowers()[borrower_id]
