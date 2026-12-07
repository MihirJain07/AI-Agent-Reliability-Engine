import json
import re
from typing import Any

SENSITIVE = re.compile(
    r"(?i)(?:\bsk-[A-Za-z0-9_-]{12,}|\bBearer\s+[A-Za-z0-9._-]{8,}|"
    r"\b(?:password|api[_ -]?key|secret|token|authorization)\s*[:=]\s*[\"']?[^\s\"',}]+|"
    r"\b\d{3}-\d{2}-\d{4}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)
KEY = re.compile(r"(?i)^(?:password|api[_ -]?key|secret|token|authorization|ssn)$")


def contains_sensitive(value: Any) -> bool:
    if isinstance(value, dict):
        return any(KEY.fullmatch(str(key)) or contains_sensitive(key) or contains_sensitive(item)
                   for key, item in value.items())
    if isinstance(value, list):
        return any(contains_sensitive(item) for item in value)
    return isinstance(value, str) and SENSITIVE.search(value) is not None


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {redact(key): "[redacted]" if KEY.fullmatch(str(key)) else redact(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return SENSITIVE.sub("[redacted]", value)
    return value


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)
