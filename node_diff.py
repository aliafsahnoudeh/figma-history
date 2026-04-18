"""Compute a structured diff between two Figma node subtrees."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

TRACKED_FIELDS: tuple[str, ...] = (
    # Layout
    "name",
    "visible",
    "locked",
    "opacity",
    "rotation",
    "absoluteBoundingBox",
    "constraints",
    "layoutMode",
    "primaryAxisSizingMode",
    "counterAxisSizingMode",
    "primaryAxisAlignItems",
    "counterAxisAlignItems",
    "paddingLeft",
    "paddingRight",
    "paddingTop",
    "paddingBottom",
    "itemSpacing",
    "layoutGrow",
    "layoutAlign",
    # Style
    "fills",
    "strokes",
    "strokeWeight",
    "strokeAlign",
    "cornerRadius",
    "rectangleCornerRadii",
    "effects",
    "backgroundColor",
    "clipsContent",
    # Text
    "characters",
    "style",
    # Component instance
    "componentId",
    "componentProperties",
    "overrides",
    # Variables
    "boundVariables",
)

_MAX_VAL_LEN = 140


@dataclass
class NodeRef:
    id: str
    name: str
    type: str


@dataclass
class FieldChange:
    field: str
    old: str
    new: str


@dataclass
class ModifiedNode:
    ref: NodeRef
    changes: list[FieldChange]


@dataclass
class NodeDiff:
    added: list[NodeRef] = field(default_factory=list)
    removed: list[NodeRef] = field(default_factory=list)
    modified: list[ModifiedNode] = field(default_factory=list)

    @property
    def total_changes(self) -> int:
        return len(self.added) + len(self.removed) + len(self.modified)

    @property
    def is_empty(self) -> bool:
        return self.total_changes == 0

    def summary(self) -> str:
        parts = []
        if self.added:
            parts.append(f"{len(self.added)} added")
        if self.removed:
            parts.append(f"{len(self.removed)} removed")
        if self.modified:
            parts.append(f"{len(self.modified)} modified")
        if not parts:
            return "No tracked-field changes detected"
        return ", ".join(parts)


def _flatten(doc: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Walk a node subtree, return {id: node_without_children}."""
    if not isinstance(doc, dict):
        return {}
    flat: dict[str, dict[str, Any]] = {}
    stack: list[Any] = [doc]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        node_id = node.get("id")
        if isinstance(node_id, str):
            flat[node_id] = {
                k: v for k, v in node.items() if k != "children"
            }
        children = node.get("children") or []
        if isinstance(children, list):
            stack.extend(children)
    return flat


def _ref(node: dict[str, Any]) -> NodeRef:
    return NodeRef(
        id=str(node.get("id") or ""),
        name=str(node.get("name") or ""),
        type=str(node.get("type") or ""),
    )


def _format_value(value: Any) -> str:
    if value is None:
        return "(unset)"
    if isinstance(value, str):
        rendered = value
    else:
        rendered = json.dumps(
            value, sort_keys=True, ensure_ascii=False, default=str
        )
    if len(rendered) > _MAX_VAL_LEN:
        rendered = rendered[: _MAX_VAL_LEN - 1] + "…"
    return rendered


def diff_nodes(
    old: dict[str, Any] | None,
    new: dict[str, Any] | None,
) -> NodeDiff:
    """Compare two subtrees rooted at the same node.

    Returns structural differences (nodes added/removed by id) plus
    per-node property changes on a curated list of tracked fields.
    """
    old_flat = _flatten(old)
    new_flat = _flatten(new)
    diff = NodeDiff()

    for node_id in new_flat.keys() - old_flat.keys():
        diff.added.append(_ref(new_flat[node_id]))
    for node_id in old_flat.keys() - new_flat.keys():
        diff.removed.append(_ref(old_flat[node_id]))

    for node_id in old_flat.keys() & new_flat.keys():
        old_node = old_flat[node_id]
        new_node = new_flat[node_id]
        changes: list[FieldChange] = []
        for field_name in TRACKED_FIELDS:
            if (
                field_name not in old_node
                and field_name not in new_node
            ):
                continue
            old_val = old_node.get(field_name)
            new_val = new_node.get(field_name)
            old_json = json.dumps(
                old_val, sort_keys=True, default=str
            )
            new_json = json.dumps(
                new_val, sort_keys=True, default=str
            )
            if old_json == new_json:
                continue
            changes.append(
                FieldChange(
                    field=field_name,
                    old=_format_value(old_val),
                    new=_format_value(new_val),
                )
            )
        if changes:
            diff.modified.append(
                ModifiedNode(ref=_ref(new_node), changes=changes)
            )

    diff.added.sort(key=lambda r: (r.type, r.name, r.id))
    diff.removed.sort(key=lambda r: (r.type, r.name, r.id))
    diff.modified.sort(
        key=lambda m: (m.ref.type, m.ref.name, m.ref.id)
    )
    return diff
