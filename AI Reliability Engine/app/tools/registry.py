from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from pydantic import Field

from app.schemas import StrictModel
from app.tools.calculator import CalculatorArgs, calculate
from app.tools.document_search import SearchArgs, search_documents
from app.tools.financial import FinancialArgs, TransactionArgs, lookup_price, simulate_transaction


class LookupArgs(StrictModel):
    key: str = Field(min_length=1, max_length=80)


@dataclass(frozen=True)
class Tool:
    arguments: type[StrictModel]
    intent: str
    run: Callable[[Any], dict[str, Any]]
    description: str


def make_registry(lookup: Callable[[LookupArgs], dict[str, Any]]) -> dict[str, Tool]:
    return {
        "calculator": Tool(CalculatorArgs, "calculate", calculate, "Arithmetic on two numbers."),
        "financial_lookup": Tool(FinancialArgs, "market_data", lookup_price, "Mock USD share price."),
        "document_search": Tool(SearchArgs, "search_docs", search_documents, "Search sample policy documents."),
        "database_lookup": Tool(LookupArgs, "lookup_record", lookup, "Read a fixture by key, e.g. acct-demo."),
        "simulate_transaction": Tool(TransactionArgs, "transaction", simulate_transaction, "Simulate a USD transfer."),
    }
