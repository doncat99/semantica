# Unify MCP entrypoint and catalog

- Record ID: 2026-12-29-unify-mcp-entrypoint
- Date / author: 2026-12-29 / Codex
- Status: implemented and focused verification passed
- Fork base revision: `bc8df69ad`

## Reason and scope

The fork had two MCP implementations: `semantica.mcp_server` and the modular
`semantica_mcp.mcp`. They exposed different tool catalogs and had diverging
documentation. This made the published `semantica-mcp` launcher disagree with
the modular server used by the package tests.

## Native capability assessment

- Canonical owner selected: `semantica_mcp.mcp.server` and its
  `semantica_mcp.mcp.tools.TOOL_DEFINITIONS` registry.
- Existing callers/tests inspected: `pyproject.toml` console entry point,
  `semantica/mcp_server/__main__.py`, `semantica_mcp/mcp/__main__.py`, package
  MCP registry tests, stdio round-trip tests and the MCP documentation.
- The old `semantica.mcp_server` implementation remains only as a compatibility
  import surface for now; its public launcher delegates to the canonical owner.

## Implementation

- `semantica.mcp_server.main()` delegates to `semantica_mcp.mcp.server.main()`.
- The modular README and package docstring now document the canonical command.
- The `semantica-mcp` console script now points directly to `semantica_mcp.mcp:main`.
- Public setup guides and OpenClaw integration defaults now use the canonical module and
  report the current 22-tool catalog.
- Added an executable consistency regression that compares initialize and
  tools/list responses from both public module launchers and requires the
  canonical 22-tool catalog.

## Limitations and follow-up

The private helper functions in `semantica.mcp_server` are still present for
existing unit coverage. They are not the public runtime owner. A later cleanup
can migrate or remove those private tests after all consumers move to the
canonical registry; this change does not claim that deletion is complete.

## Verification

Verification completed:

```text
uv run --frozen python -m unittest tests.test_mcp_entrypoint_consistency
# Result: 1 test passed
uv run --frozen pytest -q tests/test_mcp_tool_registry_consistency.py tests/test_mcp_stdio_roundtrip.py
# Result: 15 passed, 10 subtests passed
```
