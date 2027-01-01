"""Write the self-contained HTML report."""

from __future__ import annotations

import json
from pathlib import Path

TEMPLATE = Path(__file__).with_name("viewer.html")
PLACEHOLDER = "__BASHCAM_DATA__"


def render(model: dict) -> str:
    # "<" is escaped so that nothing in the recording can close the script element.
    data = json.dumps(model, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    before, after = TEMPLATE.read_text(encoding="utf-8").split(PLACEHOLDER)
    return before + data + after


def write(model: dict, path: Path) -> None:
    # Lone surrogates cannot be encoded; replace them and keep the rest of the report.
    path.write_text(render(model), encoding="utf-8", errors="replace")
