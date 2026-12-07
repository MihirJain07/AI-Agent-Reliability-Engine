from decimal import Decimal
from uuid import uuid4

from pydantic import Field

from app.schemas import ShortText, StrictModel


class FinancialArgs(StrictModel):
    symbol: str = Field(pattern=r"^[A-Z]{1,8}$")


class TransactionArgs(StrictModel):
    account: ShortText
    amount: float = Field(ge=0.01, le=1e9, multiple_of=0.01)


PRICES = {"ACME": 125.0, "NOVA": 80.5, "ORBIT": 42.0}


def lookup_price(args: FinancialArgs) -> dict[str, str | float]:
    if args.symbol not in PRICES:
        raise LookupError("Symbol unavailable in the mock market feed")
    return {"symbol": args.symbol, "price_usd": PRICES[args.symbol]}


def simulate_transaction(args: TransactionArgs) -> dict[str, str | float | bool]:
    return {
        "simulation_id": str(uuid4()),
        "account": args.account,
        "amount_usd": float(Decimal(str(args.amount)).quantize(Decimal("0.01"))),
        "simulated": True,
    }
