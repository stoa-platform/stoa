import { describe, it } from "node:test";
import assert from "node:assert/strict";
import type { parseSseChunk as ParseSseChunkFn } from "../sse-parser";

const sseParserUrl = new URL("../sse-parser.ts", import.meta.url).href;
const { parseSseChunk } = (await import(sseParserUrl)) as {
  parseSseChunk: typeof ParseSseChunkFn;
};

describe("regression/CAB-3255", () => {
  it("splits CRLF SSE streams emitted by sse-starlette into separate events", () => {
    const stream = [
      "event: deploy-started",
      'data: {"deployment_id":"dep-1","status":"in_progress"}',
      "",
      "event: deploy-success",
      'data: {"deployment_id":"dep-1","status":"success"}',
      "",
      "",
    ].join("\r\n");

    const events = parseSseChunk(stream);

    assert.deepEqual(events, [
      {
        event: "deploy-started",
        data: '{"deployment_id":"dep-1","status":"in_progress"}',
      },
      {
        event: "deploy-success",
        data: '{"deployment_id":"dep-1","status":"success"}',
      },
    ]);
  });

  it("accumulates consecutive data: lines joined by newline", () => {
    const stream = [
      "event: deploy-log",
      "data: line one",
      "data: line two",
      "",
      "",
    ].join("\r\n");

    const events = parseSseChunk(stream);

    assert.deepEqual(events, [
      {
        event: "deploy-log",
        data: "line one\nline two",
      },
    ]);
  });

  it("strips only a single leading space after data: and handles bare CR endings", () => {
    const stream = "event: deploy-log\rdata:  indented\rdata:no-space\r\r";

    const events = parseSseChunk(stream);

    assert.deepEqual(events, [
      {
        event: "deploy-log",
        data: " indented\nno-space",
      },
    ]);
  });

  it("preserves default message event type and ignores comment-only blocks", () => {
    const stream = ": heartbeat\r\n\r\ndata: hello\n\n";

    const events = parseSseChunk(stream);

    assert.deepEqual(events, [{ event: "message", data: "hello" }]);
  });
});
