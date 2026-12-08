"""LlamaIndex reader that keeps headings, paragraphs, and tables on this machine.

Scanned pages use OCRia-nano through LiteParse. LlamaParse cloud is not used.
"""

from __future__ import annotations

import json

from llama_index.core.readers.base import BaseReader
from llama_index.core.schema import Document

from app.pipeline.elements import table_to_markdown
from app.pipeline.extract import extract_pdf


class HybridPDFReader(BaseReader):
    """One Document per heading, paragraph, and table."""

    def __init__(self, workers: int | None = None):
        self.workers = workers

    def load_data(self, file, extra_info=None) -> list[Document]:
        elements, _errors, _summary = extract_pdf(str(file), workers=self.workers)
        documents: list[Document] = []
        for element in elements:
            if element.type == "table":
                text = table_to_markdown(element.rows or [])
            else:
                text = element.text
            metadata = {
                "page": element.page,
                "type": element.type,
                "confidence": round(float(element.confidence), 3),
                "source": element.source,
            }
            if element.type == "heading" and element.level is not None:
                metadata["level"] = element.level
            if element.type == "table":
                metadata["rows_json"] = json.dumps(element.rows or [], ensure_ascii=False)
            if extra_info:
                metadata.update(extra_info)
            documents.append(Document(text=text, metadata=metadata))
        return documents
