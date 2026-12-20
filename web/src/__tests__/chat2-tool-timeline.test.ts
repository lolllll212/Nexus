import { describe, expect, it } from "vitest";

import { applyMessagePatch } from "../../chat2/src/lib/messages";
import type { Message } from "../../chat2/src/types";

const base: Message = {
  id: "assistant-1",
  role: "assistant",
  content: "",
  createdAt: "2026-01-01T00:00:00.000Z",
  status: "streaming",
};

describe("applyMessagePatch", () => {
  it("merges a plain object patch", () => {
    const patched = applyMessagePatch(base, { content: "hello" });
    expect(patched.content).toBe("hello");
    expect(patched.id).toBe(base.id);
    expect(patched.status).toBe("streaming");
  });

  it("derives the patch from the message it replaces", () => {
    // The regression: spreading a function into a message merges nothing, so an
    // updater-style call was a silent no-op.
    const patched = applyMessagePatch(base, (previous) => ({
      content: `${previous.content}world`,
    }));
    expect(patched.content).toBe("world");
  });

  it("sees the current message, not a stale snapshot", () => {
    const first = applyMessagePatch(base, () => ({ content: "one" }));
    const second = applyMessagePatch(first, (previous) => ({
      content: `${previous.content}-two`,
    }));
    expect(second.content).toBe("one-two");
  });
});

describe("streaming tool timeline", () => {
  it("appends a card on tool_call and completes it on observation", () => {
    let message = base;

    message = applyMessagePatch(message, (previous) => ({
      toolCalls: [
        ...(previous.toolCalls ?? []),
        {
          id: "call-1",
          kind: "code" as const,
          label: "edit_file",
          detail: "{}",
          duration: "streaming",
          running: true,
        },
      ],
    }));

    expect(message.toolCalls).toHaveLength(1);
    expect(message.toolCalls?.[0].running).toBe(true);

    message = applyMessagePatch(message, (previous) => ({
      toolCalls: (previous.toolCalls ?? []).map((tool) =>
        tool.id === "call-1"
          ? { ...tool, running: false, result: "ok", duration: "done" }
          : tool,
      ),
    }));

    expect(message.toolCalls).toHaveLength(1);
    expect(message.toolCalls?.[0].running).toBe(false);
    expect(message.toolCalls?.[0].result).toBe("ok");
    expect(message.id).toBe(base.id);
  });

  it("keeps every card when tools are called back to back", () => {
    let message = base;
    const add = (id: string) =>
      applyMessagePatch(message, (previous) => ({
        toolCalls: [
          ...(previous.toolCalls ?? []),
          { id, kind: "search" as const, label: id, detail: "", running: true },
        ],
      }));

    for (const id of ["a", "b", "c"]) {
      message = add(id);
    }
    expect(message.toolCalls?.map((tool) => tool.id)).toEqual(["a", "b", "c"]);
  });
});
