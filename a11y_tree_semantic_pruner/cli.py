"""CLI entrypoint for a11y-tree-semantic-pruner."""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core import A11yPrunerError, prune_a11y_tree


def _demo_tree() -> Dict[str, Any]:
    return {
        "role": "RootWebArea",
        "name": "Account Settings",
        "children": [
            {
                "role": "generic",
                "children": [
                    {
                        "role": "generic",
                        "children": [
                            {"role": "heading", "name": "Profile"},
                            {"role": "textbox", "name": "Display Name", "value": "Ada Lovelace"},
                            {"role": "button", "name": "Save Changes"},
                        ],
                    }
                ],
            },
            {
                "role": "generic",
                "hidden": True,
                "children": [
                    {"role": "button", "name": "Hidden Admin Action"},
                    {"role": "StaticText", "name": "Secret"},
                ],
            },
            {"role": "img", "name": ""},
            {"role": "button", "name": "Delete Account", "disabled": True},
        ],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="a11y-tree-semantic-pruner",
        description="Prune verbose browser accessibility trees and assign deterministic [ref=eN] handles.",
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in AXTree pruning demo")
    parser.add_argument("--input", type=str, help="Path to JSON AXTree file")
    parser.add_argument("--drop-disabled", action="store_true", help="Drop disabled controls")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    if args.demo:
        report = prune_a11y_tree(_demo_tree(), drop_disabled=args.drop_disabled)
        if args.json:
            print(json.dumps(report.to_dict(), indent=2))
        else:
            print(report.rendered_text)
            print(
                f"nodes={report.original_nodes}->{report.retained_nodes} "
                f"collapsed={report.collapsed_wrappers} savings={report.token_savings_pct}%"
            )
        return 0

    if not args.input:
        parser.error("Provide --input <path> or --demo")

    try:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
        report = prune_a11y_tree(payload, drop_disabled=args.drop_disabled)
    except (OSError, json.JSONDecodeError, A11yPrunerError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.rendered_text)
        print(
            f"nodes={report.original_nodes}->{report.retained_nodes} "
            f"collapsed={report.collapsed_wrappers} savings={report.token_savings_pct}%"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
