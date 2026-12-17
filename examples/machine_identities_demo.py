"""Machine identity demo: inventory a throwaway project, values and all safe.

Builds a tiny project in a temp directory with a declared service
account, an env file holding a fake API key value, and one MCP
server, then prints the inventory in Markdown. The fake value is
in the project on purpose: watch that it never shows up in the
output. That is the whole point of the feature.

Run it with: python examples/machine_identities_demo.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from ai_bom import render_identities_markdown, scan_identities  # noqa: E402

FAKE_VALUE = "fake-demo-value-that-must-not-print"


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "demo-agent"
        root.mkdir()
        (root / "identities.json").write_text(
            json.dumps(
                {
                    "machine_identities": [
                        {
                            "name": "demo-runner",
                            "kind": "service_account",
                            "owner": "platform team",
                            "scopes": ["tickets:read"],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (root / ".env").write_text(f"OPENAI_API_KEY={FAKE_VALUE}\n", encoding="utf-8")
        (root / "mcp.json").write_text(
            json.dumps({"mcpServers": {"filesystem": {"command": "npx"}}}),
            encoding="utf-8",
        )
        inventory = scan_identities(root)
        text = render_identities_markdown(inventory)
        print(text)
        assert FAKE_VALUE not in text
        assert FAKE_VALUE not in inventory.to_json()
        print("checked: the fake credential value appears in neither output form.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
