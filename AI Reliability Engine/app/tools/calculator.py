import operator

from pydantic import Field
from typing import Literal

from app.schemas import StrictModel


class CalculatorArgs(StrictModel):
    operation: Literal["add", "subtract", "multiply", "divide", "percent"]
    left: float = Field(ge=-1e9, le=1e9)
    right: float = Field(ge=-1e9, le=1e9)


OPERATIONS = {
    "add": operator.add,
    "subtract": operator.sub,
    "multiply": operator.mul,
    "divide": operator.truediv,
    "percent": lambda value, percentage: value * percentage / 100,
}


def calculate(args: CalculatorArgs) -> dict[str, float]:
    return {"result": round(OPERATIONS[args.operation](args.left, args.right), 6)}
