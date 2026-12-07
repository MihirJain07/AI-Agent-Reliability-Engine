from dataclasses import dataclass

from app.config import Settings
from app.reliability.guardrails import Inspection
from app.schemas import Decision, Evidence, Issue, SupervisorReview

WEIGHTS = {
    "tool_exists": 0.15,
    "valid_arguments": 0.15,
    "required_information": 0.10,
    "intent_alignment": 0.15,
    "evidence_support": 0.25,
    "supervisor": 0.20,
}


def check_evidence(decision: Decision, evidence: list[Evidence]) -> list[Issue]:
    if decision.kind != "final":
        return []
    if not decision.claims:
        return [Issue(code="missing_evidence", kind="verified", message="Cite at least one retrieved value.")]
    by_step = {item.step: item.data for item in evidence}
    issues = []
    for claim in decision.claims:
        data = by_step.get(claim.step, {})
        if claim.field not in data:
            issues.append(Issue(code="unsupported_claim", kind="verified",
                                message="A cited field was absent from the recorded tool result."))
            continue
        actual = data[claim.field]
        numbers = type(actual) in (int, float) and type(claim.value) in (int, float)
        if actual != claim.value or (type(actual) is not type(claim.value) and not numbers):
            issues.append(Issue(code="contradicted_claim", kind="verified",
                                message="A cited value differs from the recorded tool result."))
    return issues


@dataclass(frozen=True)
class Score:
    value: float
    components: dict[str, float]
    outcome: str


def score(
    inspection: Inspection, evidence_issues: list[Issue], review: SupervisorReview | None,
    settings: Settings,
) -> Score:
    components = {
        "tool_exists": float(inspection.exists),
        "valid_arguments": float(inspection.valid),
        "required_information": float(inspection.complete),
        "intent_alignment": float(inspection.consistent),
        "evidence_support": float(not evidence_issues),
        "supervisor": review.confidence if review else 0.0,
    }
    value = round(sum(WEIGHTS[key] * component for key, component in components.items()), 4)
    if inspection.blocked or (review and review.status == "block"):
        return Score(0.0, components, "block")
    if inspection.issues or evidence_issues or review is None or review.status == "revise" or review.issues:
        value = min(value, (settings.approve_threshold + settings.retry_threshold) / 2)
    if value >= settings.approve_threshold:
        outcome = "approve"
    elif value >= settings.retry_threshold:
        outcome = "revise"
    else:
        outcome = "block"
    return Score(value, components, outcome)
