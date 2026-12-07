from dataclasses import dataclass

from app.schemas import Decision, Issue, SupervisorReview


@dataclass(frozen=True)
class Feedback:
    proposal: Decision | None
    issues: list[Issue]
    correction: str

    def as_dict(self) -> dict:
        return {
            "proposal": self.proposal.model_dump(mode="json") if self.proposal else None,
            "issues": [item.model_dump() for item in self.issues],
            "correction": self.correction,
        }


def feedback_for(
    proposal: Decision, issues: list[Issue], review: SupervisorReview | None,
) -> Feedback:
    return Feedback(proposal, issues, review.correction if review else "Return a valid structured decision.")
