"""Turn a uiautomator XML dump into a compact, agent-friendly snapshot."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from typing import Any, Iterator

BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
EDITABLE_CLASSES = ("EditText", "AutoCompleteTextView", "TextInputEditText")


def parse_bounds(value: str | None) -> tuple[int, int, int, int] | None:
    match = BOUNDS_RE.fullmatch(value or "")
    if not match:
        return None
    x1, y1, x2, y2 = (int(part) for part in match.groups())
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


def center(bounds: tuple[int, int, int, int]) -> tuple[int, int]:
    x1, y1, x2, y2 = bounds
    return (x1 + x2) // 2, (y1 + y2) // 2


def short_class(name: str) -> str:
    return name.rsplit(".", 1)[-1] if name else "View"


def is_editable(node: ET.Element) -> bool:
    cls = node.get("class") or ""
    if any(marker in cls for marker in EDITABLE_CLASSES):
        return True
    return node.get("editable") == "true" or node.get("input-type") not in (None, "0")


def walk(node: ET.Element) -> Iterator[ET.Element]:
    yield node
    for child in node:
        yield from walk(child)


def build_snapshot(xml: str, *, max_elements: int = 120) -> dict[str, Any]:
    root = ET.fromstring(xml)

    rows: list[dict[str, Any]] = []

    def visit(
        node: ET.Element,
        inherited_clickable: tuple[int, int] | None = None,
        depth: int = 0,
    ) -> None:
        bounds = parse_bounds(node.get("bounds"))
        clickable = node.get("clickable") == "true"
        long_clickable = node.get("long-clickable") == "true"
        scrollable = node.get("scrollable") == "true"
        checkable = node.get("checkable") == "true"
        selected = node.get("selected") == "true"
        editable = is_editable(node)

        own_center = center(bounds) if bounds else None
        tap_center = own_center if clickable else inherited_clickable or own_center
        tap_source = "self" if clickable else ("parent" if inherited_clickable else "none")

        text = (node.get("text") or "").strip()
        desc = (node.get("content-desc") or "").strip()
        resource_id = (node.get("resource-id") or "").strip()
        label = text or desc

        if (
            label
            or clickable
            or long_clickable
            or scrollable
            or editable
            or checkable
            or selected
        ):
            row: dict[str, Any] = {
                "ref": f"e{len(rows) + 1}",
                "class": short_class(node.get("class") or ""),
                "bounds": list(bounds) if bounds else None,
                "center": list(own_center) if own_center else None,
                "clickable": clickable,
                "enabled": node.get("enabled") != "false",
            }
            if text:
                row["text"] = text
            if desc and desc != text:
                row["desc"] = desc
            if resource_id:
                row["id"] = resource_id
            if tap_center:
                row["tap"] = list(tap_center)
                if tap_source != "self":
                    row["tap_from"] = tap_source
            if long_clickable:
                row["long_clickable"] = True
            if scrollable:
                row["scrollable"] = True
            if editable:
                row["editable"] = True
            if checkable:
                row["checked"] = node.get("checked") == "true"
            if selected:
                row["selected"] = True
            if node.get("focused") == "true":
                row["focused"] = True
            if node.get("password") == "true":
                row["password"] = True
            if depth:
                row["depth"] = depth
            rows.append(row)

        next_clickable = inherited_clickable
        if clickable and own_center:
            next_clickable = own_center
        for child in node:
            visit(child, next_clickable, depth + 1)

    visit(root)

    # The <hierarchy> element itself has neither bounds nor a package. Both live
    # on the first node, so derive them from the tree rather than the wrapper.
    max_x = 0
    max_y = 0
    package = root.get("package")
    for node in walk(root):
        if not package and node.get("package"):
            package = node.get("package")
        bounds = parse_bounds(node.get("bounds"))
        if bounds:
            max_x = max(max_x, bounds[2])
            max_y = max(max_y, bounds[3])
    screen = [max_x, max_y] if max_x and max_y else None

    visible_rows = rows[: max(1, min(int(max_elements), 500))]
    snapshot_id = hashlib.sha1(xml.encode("utf-8")).hexdigest()[:12]

    return {
        "snapshot_id": snapshot_id,
        "package": package,
        "rotation": int(root.get("rotation") or 0),
        "screen": screen,
        "element_count": len(rows),
        "returned_count": len(visible_rows),
        "truncated": len(rows) > len(visible_rows),
        "elements": visible_rows,
    }


def find_by_ref(snapshot: dict[str, Any], ref: str) -> dict[str, Any] | None:
    for row in snapshot.get("elements", []):
        if row.get("ref") == ref:
            return row
    return None


def find_by_text(snapshot: dict[str, Any], query: str) -> list[dict[str, Any]]:
    """Find elements by exact text/desc, then exact ID, then case-insensitive contains."""
    query = query.strip()
    if not query:
        return []
    elements = snapshot.get("elements", [])

    def fields(row: dict[str, Any]) -> tuple[str, str, str]:
        return (
            row.get("text") or "",
            row.get("desc") or "",
            row.get("id") or "",
        )

    exact = [row for row in elements if query in fields(row)]
    if exact:
        return exact

    folded = query.casefold()
    insensitive = [
        row for row in elements if any(folded == field.casefold() for field in fields(row))
    ]
    if insensitive:
        return insensitive

    return [
        row
        for row in elements
        if any(folded in field.casefold() for field in fields(row) if field)
    ]
