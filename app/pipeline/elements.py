"""Structured pieces extracted from a PDF page."""

from __future__ import annotations

from dataclasses import dataclass


def table_to_markdown(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    normalized = [list(row) + [""] * (width - len(row)) for row in rows]

    def cell(value: str) -> str:
        text = " ".join((value or "").replace("|", "\\|").split())
        return text

    lines = [
        "| " + " | ".join(cell(value) for value in normalized[0]) + " |",
        "| " + " | ".join("---" for _ in range(width)) + " |",
    ]
    for row in normalized[1:]:
        lines.append("| " + " | ".join(cell(value) for value in row) + " |")
    return "\n".join(lines)


@dataclass
class Element:
    type: str
    page: int
    text: str = ""
    level: int | None = None
    rows: list[list[str]] | None = None
    confidence: float = 1.0
    source: str = "digital"
    top: float = 0.0
    bbox: tuple[float, float, float, float] | None = None
    line: int | None = None
    cells: list[str] | None = None

    def to_public(self) -> dict:
        data = {
            "type": self.type,
            "page": self.page,
            "level": self.level if self.type == "heading" else None,
            "confidence": round(float(self.confidence), 3),
            "source": self.source,
        }
        if self.line:
            data["line"] = self.line
        if self.cells:
            data["cells"] = self.cells
        if self.type == "table":
            data["rows"] = self.rows or []
            data["text"] = table_to_markdown(self.rows or [])
        else:
            data["text"] = self.text
        return data

    def to_dict(self) -> dict:
        payload = self.to_public()
        payload["top"] = self.top
        if self.bbox is not None:
            payload["bbox"] = [float(value) for value in self.bbox]
        return payload

    @classmethod
    def from_dict(cls, payload: dict) -> "Element":
        return cls(
            type=payload["type"],
            page=int(payload["page"]),
            text=payload.get("text") or "",
            level=payload.get("level"),
            rows=payload.get("rows"),
            confidence=float(payload.get("confidence") or 0),
            source=payload.get("source") or "digital",
            top=float(payload.get("top") or 0),
            bbox=tuple(payload["bbox"]) if payload.get("bbox") else None,
            line=payload.get("line"),
            cells=payload.get("cells"),
        )
