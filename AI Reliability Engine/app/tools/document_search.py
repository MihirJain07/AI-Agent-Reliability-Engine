from pathlib import Path

from app.schemas import ShortText, StrictModel


class SearchArgs(StrictModel):
    query: ShortText


DOCUMENT_ROOT = Path(__file__).resolve().parents[2] / "examples" / "documents"


def search_documents(args: SearchArgs) -> dict[str, str]:
    terms = set(args.query.casefold().split())
    matches: list[tuple[int, str, str]] = []
    for path in sorted(DOCUMENT_ROOT.glob("*.txt")):
        for line in path.read_text(encoding="utf-8").splitlines():
            score = sum(term in line.casefold() for term in terms)
            if score:
                matches.append((score, path.name, line))
    if not matches:
        raise LookupError("No matching local document")
    _, name, excerpt = max(matches, key=lambda item: item[0])
    return {"document": name, "excerpt": excerpt}
