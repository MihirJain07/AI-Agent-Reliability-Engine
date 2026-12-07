import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.config import Settings
from app.schemas import Decision, Issue, StrictModel
from app.tools.financial import TransactionArgs
from app.tools.registry import Tool
from app.reliability.sensitive import contains_sensitive

WRITE_SQL = re.compile(
    r"\b(?:delete\s+from|drop\s+(?:table|database|schema)|truncate\b|"
    r"alter\s+table|update\s+\w+\s+set|insert\s+into)\b", re.IGNORECASE
)


@dataclass
class Inspection:
    arguments: StrictModel | None = None
    exists: bool = True
    valid: bool = True
    complete: bool = True
    consistent: bool = True
    blocked: bool = False
    issues: list[Issue] = field(default_factory=list)

    def add(self, code: str, message: str, *, blocked: bool = False) -> None:
        self.issues.append(Issue(code=code, kind="verified", message=message))
        self.blocked |= blocked


def inspect(
    decision: Decision, registry: dict[str, Tool], settings: Settings, authorized: bool,
) -> Inspection:
    result = Inspection()
    if contains_sensitive(decision.model_dump(mode="json")):
        result.add("sensitive_data", "The decision contains a possible secret.", blocked=True)
    if decision.kind == "final":
        return result

    name = decision.tool
    tool = registry.get(name or "")
    if tool is None:
        result.exists = False
        result.add("unknown_tool", "Use an available tool from the advertised registry.")
        return result
    if name not in settings.allowed_tools:
        result.add("disallowed_tool", "The tool is disabled by policy.", blocked=True)
    if decision.intent != tool.intent:
        result.consistent = False
        result.add("intent_mismatch", "Select a tool whose purpose matches the declared intent.")
    if name == "database_lookup" and any(
        isinstance(value, str) and WRITE_SQL.search(value) for value in decision.arguments.values()
    ):
        result.add("database_write", "The database tool only accepts read-only lookup keys.", blocked=True)
    if name == "simulate_transaction" and not authorized:
        result.add("authorization_required", "Transaction authorization is required.", blocked=True)

    try:
        result.arguments = tool.arguments.model_validate(decision.arguments)
    except ValidationError as exc:
        result.valid = False
        for error in exc.errors(include_input=False)[:10]:
            if error["type"] == "missing":
                result.complete = False
                result.add("missing_argument", f"Required argument: {error['loc'][0]}.")
            else:
                result.add("invalid_argument", f"Invalid tool parameters ({error['type']}).")
    if isinstance(result.arguments, TransactionArgs) and result.arguments.amount > settings.transaction_limit:
        result.add("transaction_limit", "The amount exceeds the simulated transaction limit.", blocked=True)
    return result


def validate_baseline(tool: Tool, arguments: dict[str, Any]) -> StrictModel:
    # The benchmark baseline retains the tool's typed interface.
    return tool.arguments.model_validate(arguments)
