import assert from "node:assert/strict";
import test from "node:test";

import { JSDOM } from "jsdom";
import React from "react";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://localhost" });
Object.assign(globalThis, {
  window: dom.window,
  document: dom.window.document,
  HTMLElement: dom.window.HTMLElement,
  Node: dom.window.Node,
  File: dom.window.File,
  FormData: dom.window.FormData,
});
Object.defineProperty(globalThis, "navigator", { configurable: true, value: dom.window.navigator });
(globalThis as typeof globalThis & { React: typeof React }).React = React;

const { cleanup, fireEvent, render, waitFor } = await import("@testing-library/react");
const { ImportExportWorkspace } = await import("../src/workspaces/ImportExportWorkspace/ImportExportWorkspace.tsx");

test.afterEach(() => {
  cleanup();
  delete (globalThis as typeof globalThis & { fetch?: typeof fetch }).fetch;
});

test("replace requires confirmation and sends the explicit mode", async () => {
  const requests: string[] = [];
  let confirmResult = false;
  window.confirm = () => confirmResult;
  globalThis.fetch = async (input) => {
    requests.push(String(input));
    return new Response(JSON.stringify({
      nodes_imported: 2,
      edges_imported: 1,
      nodes_removed: 1,
      edges_removed: 1,
    }), { status: 200, headers: { "content-type": "application/json" } });
  };

  const view = render(<ImportExportWorkspace />);
  const input = view.container.querySelector('input[type="file"]');
  assert.ok(input);
  fireEvent.change(input, { target: { files: [new File(["{}"], "snapshot.json", { type: "application/json" })] } });
  fireEvent.click(view.getByRole("button", { name: "Replace session" }));
  const replace = view.getByRole("button", { name: "Replace session graph" });

  await waitFor(() => assert.equal((replace as HTMLButtonElement).disabled, false));
  fireEvent.click(replace);
  assert.deepEqual(requests, []);

  confirmResult = true;
  fireEvent.click(replace);
  await waitFor(() => assert.deepEqual(requests, ["/api/import?mode=replace"]));
  assert.match(view.getByText(/Replaced session: 2 nodes/).textContent ?? "", /1 nodes · 1 edges removed/);
});

test("add remains selected by default and uploads using additive mode", async () => {
  const requests: string[] = [];
  globalThis.fetch = async (input) => {
    requests.push(String(input));
    return new Response(JSON.stringify({ nodes_imported: 1, edges_imported: 0 }), { status: 200 });
  };
  const view = render(<ImportExportWorkspace />);
  const addMode = view.getByRole("button", { name: "Add", exact: true });
  assert.equal(addMode.getAttribute("aria-pressed"), "true");
  const input = view.container.querySelector('input[type="file"]');
  assert.ok(input);
  fireEvent.change(input, { target: { files: [new File(["{}"], "graph.json", { type: "application/json" })] } });
  const add = view.getByRole("button", { name: "Add to graph" });
  await waitFor(() => assert.equal((add as HTMLButtonElement).disabled, false));
  fireEvent.click(add);

  await waitFor(() => assert.deepEqual(requests, ["/api/import?mode=add"]));
  assert.match(view.getByText(/Added 1 nodes/).textContent ?? "", /0 edges/);
});
