import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


def validate_json_text(value: JsonValue) -> None:
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except ValueError as exc:
        raise ValueError("Expected finite, UTF-8 JSON data") from exc
    if b"\\u0000" in encoded.replace(b"\\\\", b""):
        raise ValueError("Null characters are not supported")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Issue(StrictModel):
    code: ShortText
    kind: Literal["verified", "suspected"]
    message: ShortText


class Claim(StrictModel):
    step: int = Field(ge=1)
    field: ShortText
    value: JsonValue


class Decision(StrictModel):
    kind: Literal["tool", "final"]
    intent: Literal["calculate", "market_data", "search_docs", "lookup_record", "transaction", "answer"]
    summary: ShortText
    tool: ShortText | None = None
    arguments: dict[str, JsonValue] = Field(default_factory=dict, max_length=12)
    claims: list[Claim] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def check_shape(self) -> "Decision":
        validate_json_text(self.model_dump())
        if self.kind == "tool" and (self.tool is None or self.claims):
            raise ValueError("Tool decisions need a tool name and cannot contain final claims")
        if self.kind == "final" and (self.tool is not None or self.arguments or self.intent != "answer"):
            raise ValueError("Final decisions use answer intent and claims only")
        return self


class SupervisorReview(StrictModel):
    confidence: float = Field(ge=0, le=1)
    status: Literal["approve", "revise", "block"]
    issues: list[Issue] = Field(default_factory=list, max_length=10)
    explanation: ShortText
    correction: ShortText

    @model_validator(mode="after")
    def check_text(self) -> "SupervisorReview":
        validate_json_text(self.model_dump())
        return self


class Evidence(StrictModel):
    step: int
    tool: str
    data: dict[str, JsonValue]

    @model_validator(mode="after")
    def check_data(self) -> "Evidence":
        validate_json_text(self.model_dump())
        return self


class RunRequest(StrictModel):
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    scenario: Literal["success", "hallucination", "unsafe", "invalid", "tool_failure"] | None = None

    @model_validator(mode="after")
    def check_prompt(self) -> "RunRequest":
        validate_json_text(self.prompt)
        return self
