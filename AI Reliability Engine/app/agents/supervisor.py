from pydantic import ValidationError

from app.agents.providers import Context, Provider, ProviderError
from app.schemas import Decision, Issue, SupervisorReview
from app.reliability.sensitive import contains_sensitive


def review_decision(
    provider: Provider, context: Context, decision: Decision, issues: list[Issue],
) -> tuple[SupervisorReview | None, Issue | None]:
    try:
        raw = provider.review(context, decision, issues)
        review = (SupervisorReview.model_validate_json(raw) if isinstance(raw, str)
                  else SupervisorReview.model_validate(raw))
        if contains_sensitive(review.model_dump(mode="json")):
            raise ValueError("Sensitive review")
        # Model-generated observations cannot establish verified errors.
        return review.model_copy(update={
            "issues": [item.model_copy(update={"kind": "suspected"}) for item in review.issues]
        }), None
    except (ProviderError, ValidationError, ValueError):
        return None, Issue(code="supervisor_unavailable", kind="verified",
                           message="The supervisor did not return a usable evaluation.")
