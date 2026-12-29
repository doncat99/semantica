"""Public MCP entry points must expose one canonical contract.

``semantica-mcp`` and ``python -m semantica.mcp_server`` are the documented
compatibility entry points.  The modular ``semantica_mcp.mcp`` package owns the
runtime; this test proves every public launcher delegates to the same
initialize and tools/list responses.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest


REQUESTS = (
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "entrypoint-consistency", "version": "1"},
    }},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
)


def _run(command: list[str]) -> dict[int, dict]:
    payload = "".join(json.dumps(request) + "\n" for request in REQUESTS)
    process = subprocess.run(
        command,
        input=payload,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if process.returncode != 0:
        raise AssertionError(f"{command!r} failed: {process.stderr}")
    responses = [json.loads(line) for line in process.stdout.splitlines() if line.strip()]
    return {response["id"]: response for response in responses}


class TestMCPEntrypointConsistency(unittest.TestCase):
    def test_compatibility_entrypoint_matches_canonical_runtime(self):
        canonical = _run([sys.executable, "-m", "semantica_mcp.mcp"])
        compatibility = _run([sys.executable, "-m", "semantica.mcp_server"])
        console = _run(["semantica-mcp"])

        self.assertEqual(compatibility[1], canonical[1])
        self.assertEqual(console[1], canonical[1])
        self.assertEqual(
            compatibility[2]["result"]["tools"],
            canonical[2]["result"]["tools"],
        )
        self.assertEqual(console[2]["result"]["tools"], canonical[2]["result"]["tools"])
        self.assertEqual(len(canonical[2]["result"]["tools"]), 22)


if __name__ == "__main__":
    unittest.main()
