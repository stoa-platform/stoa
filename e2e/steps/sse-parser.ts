/**
 * Parse SSE text stream into individual events.
 * Supports LF, CRLF (e.g. sse-starlette), and CR line endings,
 * and accumulates multi-line `data:` fields joined with "\n".
 */
export interface SseEvent {
  event: string;
  data: string;
}

export function parseSseChunk(text: string): SseEvent[] {
  const events: SseEvent[] = [];
  const normalized = text.replace(/\r\n?/g, "\n");
  const blocks = normalized.split("\n\n").filter(Boolean);
  for (const block of blocks) {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) {
        event = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).replace(/^ /, ""));
      }
    }
    const data = dataLines.join("\n");
    if (data || event !== "message") {
      events.push({ event, data });
    }
  }
  return events;
}
