"""Returns the citations already attached to a preliminary label.

The project stores a vector index for a later retrieval phase. This diagnosis
phase uses the curated references on each pattern so every impression can show
its source without an external model.
"""

from app.modules.machine_learning.knowledge import CONDITIONS, REFERENCES


def citations_for(code: str) -> list[dict]:
    for condition in CONDITIONS:
        if condition["code"] == code:
            return list(condition["references"])
    if code == "URGENT-REVIEW":
        return list(REFERENCES["cauda"]) + list(REFERENCES["stroke"][1:])
    return []
