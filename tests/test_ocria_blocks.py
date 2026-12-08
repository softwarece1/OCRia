"""Map LiteParse blocks into extractor elements without loading the models."""

from __future__ import annotations

from types import SimpleNamespace

from app.pipeline.ocria import blocks_to_elements


def _rect(x, y, width, height):
    return SimpleNamespace(x=x, y=y, width=width, height=height)


def _cell(text, x, y):
    return SimpleNamespace(text=text, bbox=_rect(x, y, 40, 12), text_item_indices=[])


def test_blocks_become_heading_table_and_paragraph():
    items = [
        SimpleNamespace(text="Invoice Summary", x=70, y=40, width=120, height=18, confidence=0.99),
        SimpleNamespace(text="Bolt", x=80, y=100, width=30, height=12, confidence=0.8),
        SimpleNamespace(text="4", x=200, y=100, width=10, height=12, confidence=0.7),
    ]
    heading = SimpleNamespace(
        kind="heading",
        text="Invoice Summary",
        level=1,
        marker=None,
        lines=None,
        header=None,
        rows=None,
        bbox=_rect(70, 40, 120, 18),
        text_item_indices=[0],
    )
    table = SimpleNamespace(
        kind="merged_table",
        text=None,
        level=None,
        marker=None,
        lines=None,
        header=None,
        rows=[
            [_cell("Item", 80, 80), _cell("Qty", 200, 80)],
            [_cell("Bolt", 80, 100), _cell("4", 200, 100)],
        ],
        bbox=_rect(70, 78, 180, 40),
        text_item_indices=[],
    )
    note = SimpleNamespace(
        kind="list_item",
        text="Warehouse copy",
        level=1,
        marker="•",
        lines=None,
        header=None,
        rows=None,
        bbox=_rect(70, 140, 90, 12),
        text_item_indices=[],
    )
    page = SimpleNamespace(blocks=[heading, table, note], text_items=items)
    elements = blocks_to_elements(page, 3, origin=(10, 20))

    assert [element.type for element in elements] == ["heading", "table", "paragraph"]
    assert elements[0].text == "Invoice Summary"
    assert elements[0].page == 3
    assert elements[0].source == "ocria"
    assert elements[0].bbox[0] == 80
    assert elements[0].bbox[1] == 60
    assert elements[0].confidence == 0.99
    assert elements[1].rows == [["Item", "Qty"], ["Bolt", "4"]]
    assert elements[1].confidence == (0.8 + 0.7) / 2
    assert elements[2].text == "• Warehouse copy"
    assert elements[2].top == 160
