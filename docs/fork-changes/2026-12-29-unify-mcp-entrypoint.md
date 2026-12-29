# Unify MCP entrypoint and catalog

- Record ID: 2026-12-29-unify-mcp-entrypoint
- Date / author: 2026-12-29 / Codex
- Status: implemented, legacy owner removed, focused verification passed
- Fork base revision: `bc8df69ad`

## Reason and scope

The fork had two MCP implementations: an older `semantica.mcp_server` tree and
the modular `semantica_mcp.mcp` tree. They exposed different tool catalogs and
had diverging documentation, creating runtime drift.

## Native capability assessment

- Canonical owner selected: `semantica_mcp.mcp.server` and its
  `semantica_mcp.mcp.tools.TOOL_DEFINITIONS` registry.
- Existing callers/tests inspected: `pyproject.toml` console entry point,
  `semantica/mcp_server/__main__.py`, `semantica_mcp/mcp/__main__.py`, package
  MCP registry tests, stdio round-trip tests and the MCP documentation.
- The old `semantica.mcp_server` tree was superseded and is removed in this
  change; no compatibility runtime or fallback remains.

## Implementation

- Deleted `semantica/mcp_server/` and migrated its remaining test coverage to the
  canonical session/tool owners.
- The modular README and package docstring now document the canonical command.
- The `semantica-mcp` console script now points directly to `semantica_mcp.mcp:main`.
- Public setup guides and OpenClaw integration defaults now use the canonical module and
  report the current 22-tool catalog.
- Added an executable consistency regression that compares initialize and
  tools/list responses from both public module launchers and requires the
  canonical 22-tool catalog.

## Deletion boundary

The old `semantica.mcp_server` package, module entry point, private helpers, and
tests that asserted that implementation are deleted. The public owner is now
only `semantica_mcp.mcp.server` with `semantica_mcp.mcp.tools.TOOL_DEFINITIONS`.

## Verification

Verification completed:

```text
uv run --frozen python -m unittest tests.test_mcp_entrypoint_consistency
# Result: 1 test passed
uv run --frozen pytest -q tests/test_mcp_*.py tests/test_graph_file_lock.py
# Result: 260 passed, 14 skipped, 44 subtests passed
```
