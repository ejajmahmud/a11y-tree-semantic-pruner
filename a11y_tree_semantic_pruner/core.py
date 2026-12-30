"""Core accessibility tree pruning, wrapper collapsing, and [ref=eN] assignment."""
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Tuple


DEFAULT_INTERACTIVE_ROLES: FrozenSet[str] = frozenset(
    {
        "button",
        "link",
        "textbox",
        "searchbox",
        "combobox",
        "checkbox",
        "radio",
        "switch",
        "menuitem",
        "menuitemcheckbox",
        "menuitemradio",
        "option",
        "tab",
        "slider",
        "spinbutton",
        "treeitem",
    }
)

DEFAULT_LANDMARK_ROLES: FrozenSet[str] = frozenset(
    {
        "RootWebArea",
        "document",
        "main",
        "navigation",
        "banner",
        "contentinfo",
        "complementary",
        "region",
        "dialog",
        "alertdialog",
        "form",
        "table",
        "list",
        "heading",
        "alert",
        "status",
    }
)

WRAPPER_ROLES: FrozenSet[str] = frozenset({"generic", "none", "presentation", "group", "div", "span", ""})
TEXT_ROLES: FrozenSet[str] = frozenset({"StaticText", "InlineTextBox", "text"})


class A11yPrunerError(ValueError):
    """Raised when an accessibility tree payload is malformed."""


@dataclass
class PrunedNode:
    """Normalized accessibility node after pruning."""

    role: str
    name: str = ""
    ref: Optional[str] = None
    value: Optional[str] = None
    states: List[str] = field(default_factory=list)
    bounds: Optional[Dict[str, float]] = None
    children: List["PrunedNode"] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"role": self.role}
        if self.ref:
            out["ref"] = self.ref
        if self.name:
            out["name"] = self.name
        if self.value is not None:
            out["value"] = self.value
        if self.states:
            out["states"] = list(self.states)
        if self.bounds is not None:
            out["bounds"] = dict(self.bounds)
        if self.children:
            out["children"] = [c.to_dict() for c in self.children]
        return out


@dataclass(frozen=True)
class PruneReport:
    """Summary of pruned AXTree, ref lookup table, and token compression metrics."""

    pruned_tree: Optional[Dict[str, Any]]
    ref_map: Dict[str, Dict[str, Any]]
    rendered_text: str
    original_nodes: int
    retained_nodes: int
    dropped_invisible: int
    dropped_disabled: int
    dropped_decorative: int
    collapsed_wrappers: int
    estimated_tokens_before: int
    estimated_tokens_after: int
    token_savings_pct: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _count_nodes(node: Dict[str, Any]) -> int:
    children = node.get("children", [])
    if not isinstance(children, list):
        raise A11yPrunerError("'children' must be a list when provided.")
    return 1 + sum(_count_nodes(c) for c in children if isinstance(c, dict))


def _count_pruned(node: Optional[PrunedNode]) -> int:
    if node is None:
        return 0
    return 1 + sum(_count_pruned(c) for c in node.children)


class A11yTreePruner:
    """Prunes noisy browser AXTree payloads for compact, deterministic LLM grounding."""

    def __init__(
        self,
        drop_disabled: bool = False,
        max_text_len: int = 120,
        interactive_roles: FrozenSet[str] = DEFAULT_INTERACTIVE_ROLES,
        landmark_roles: FrozenSet[str] = DEFAULT_LANDMARK_ROLES,
    ) -> None:
        if max_text_len <= 0:
            raise A11yPrunerError("max_text_len must be positive.")
        self.drop_disabled = drop_disabled
        self.max_text_len = max_text_len
        self.interactive_roles = interactive_roles
        self.landmark_roles = landmark_roles

    def _truncate(self, text: str) -> str:
        clean = " ".join(text.split())
        if len(clean) <= self.max_text_len:
            return clean
        return clean[: self.max_text_len - 3] + "..."

    def _extract_states(self, raw: Dict[str, Any]) -> List[str]:
        states: List[str] = []
        for flag in ("disabled", "focused", "checked", "selected", "expanded", "required", "readonly"):
            val = raw.get(flag)
            if val is True:
                states.append(flag)
        if isinstance(raw.get("states"), list):
            for s in raw["states"]:
                s_str = str(s)
                if s_str and s_str not in states:
                    states.append(s_str)
        return states

    def _is_invisible(self, raw: Dict[str, Any]) -> bool:
        if raw.get("hidden") is True or raw.get("aria_hidden") is True or raw.get("inert") is True:
            return True
        if raw.get("visible") is False:
            return True
        bounds = raw.get("bounds")
        if isinstance(bounds, dict):
            w = bounds.get("width")
            h = bounds.get("height")
            if (isinstance(w, (int, float)) and w <= 0) or (isinstance(h, (int, float)) and h <= 0):
                return True
        return False

    def _prune_recursive(
        self,
        raw: Dict[str, Any],
        stats: Dict[str, int],
        is_root: bool = False,
    ) -> List[PrunedNode]:
        if not isinstance(raw, dict):
            raise A11yPrunerError("Each AXTree node must be a dict.")

        if self._is_invisible(raw):
            stats["dropped_invisible"] += _count_nodes(raw)
            return []

        role = str(raw.get("role", "")).strip()
        name = self._truncate(str(raw.get("name", "") or ""))
        value_raw = raw.get("value")
        value = self._truncate(str(value_raw)) if value_raw is not None else None
        states = self._extract_states(raw)

        if self.drop_disabled and "disabled" in states and not is_root:
            stats["dropped_disabled"] += _count_nodes(raw)
            return []

        if role in {"none", "presentation"} and not name and not is_root:
            children_raw = raw.get("children", [])
            if not children_raw:
                stats["dropped_decorative"] += 1
                return []

        if role in TEXT_ROLES and not name and not value:
            stats["dropped_decorative"] += 1
            return []

        if role in {"image", "img"} and not name and str(raw.get("alt", "")).strip() == "":
            if not raw.get("children"):
                stats["dropped_decorative"] += 1
                return []

        pruned_children: List[PrunedNode] = []
        for child in raw.get("children", []):
            if isinstance(child, dict):
                pruned_children.extend(self._prune_recursive(child, stats, is_root=False))

        is_interactive = role in self.interactive_roles
        is_landmark = role in self.landmark_roles
        has_payload = bool(name or value is not None or is_interactive or is_landmark)

        if not is_root and role in WRAPPER_ROLES and not name and value is None and not states:
            if not pruned_children:
                stats["dropped_decorative"] += 1
                return []
            if len(pruned_children) == 1:
                stats["collapsed_wrappers"] += 1
                return pruned_children
            stats["collapsed_wrappers"] += 1
            return pruned_children

        if not is_root and not has_payload and not pruned_children:
            stats["dropped_decorative"] += 1
            return []

        bounds = raw.get("bounds") if isinstance(raw.get("bounds"), dict) else None
        node = PrunedNode(
            role=role or "unknown",
            name=name,
            value=value,
            states=states,
            bounds=bounds,
            children=pruned_children,
        )
        return [node]

    def _assign_refs_and_render(self, root: Optional[PrunedNode]) -> Tuple[Dict[str, Dict[str, Any]], str]:
        ref_map: Dict[str, Dict[str, Any]] = {}
        lines: List[str] = []
        counter = 0

        def walk(node: PrunedNode, depth: int, path: str) -> None:
            nonlocal counter
            should_ref = (
                node.role in self.interactive_roles
                or (depth > 0 and node.role in self.landmark_roles and bool(node.name))
                or (depth > 0 and bool(node.name) and node.role not in TEXT_ROLES)
            )
            if should_ref:
                counter += 1
                ref_id = f"e{counter}"
                node.ref = ref_id
                ref_map[ref_id] = {
                    "ref": ref_id,
                    "role": node.role,
                    "name": node.name,
                    "value": node.value,
                    "states": list(node.states),
                    "bounds": node.bounds,
                    "path": path,
                }
            parts = [f"{node.role}"]
            if node.ref:
                parts.append(f"[ref={node.ref}]")
            if node.name:
                parts.append(f'"{node.name}"')
            if node.value is not None:
                parts.append(f"value={json.dumps(node.value)}")
            if node.states:
                parts.append("[" + ",".join(node.states) + "]")
            lines.append(("  " * depth) + " ".join(parts))
            for idx, child in enumerate(node.children):
                walk(child, depth + 1, f"{path}/{node.role}[{idx}]")

        if root is not None:
            walk(root, 0, f"/{root.role}")
        return ref_map, "\n".join(lines)

    def prune(self, tree: Dict[str, Any]) -> PruneReport:
        """Prune a raw AXTree dict and return PruneReport."""
        if not isinstance(tree, dict) or not tree:
            raise A11yPrunerError("AXTree root must be a non-empty dict.")
        original_nodes = _count_nodes(tree)
        raw_json = json.dumps(tree, separators=(",", ":"))
        tokens_before = _estimate_tokens(raw_json)

        stats = {
            "dropped_invisible": 0,
            "dropped_disabled": 0,
            "dropped_decorative": 0,
            "collapsed_wrappers": 0,
        }
        result_nodes = self._prune_recursive(tree, stats, is_root=True)
        root_node = result_nodes[0] if result_nodes else None
        ref_map, rendered_text = self._assign_refs_and_render(root_node)
        retained = _count_pruned(root_node)
        tokens_after = _estimate_tokens(rendered_text)
        savings = 0.0 if tokens_before == 0 else round(max(0.0, (tokens_before - tokens_after) / tokens_before) * 100.0, 2)

        return PruneReport(
            pruned_tree=root_node.to_dict() if root_node else None,
            ref_map=ref_map,
            rendered_text=rendered_text,
            original_nodes=original_nodes,
            retained_nodes=retained,
            dropped_invisible=stats["dropped_invisible"],
            dropped_disabled=stats["dropped_disabled"],
            dropped_decorative=stats["dropped_decorative"],
            collapsed_wrappers=stats["collapsed_wrappers"],
            estimated_tokens_before=tokens_before,
            estimated_tokens_after=tokens_after,
            token_savings_pct=savings,
        )


def prune_a11y_tree(tree: Dict[str, Any], drop_disabled: bool = False, max_text_len: int = 120) -> PruneReport:
    """Convenience wrapper to prune an accessibility tree dict."""
    return A11yTreePruner(drop_disabled=drop_disabled, max_text_len=max_text_len).prune(tree)
