import type { Message } from "../types";

/**
 * A change to a message: either the fields themselves, or a function that
 * derives them from the message being replaced.
 *
 * The updater form is not a convenience - streaming needs it. A `tool_call`
 * event arrives before the assistant message has finished, so the new tool card
 * has to be appended to whatever tool cards already exist. Reading them from a
 * closed-over snapshot drops the ones added since, and spreading a function
 * into the message (what this used to do) merges nothing at all.
 */
export type MessagePatch = Partial<Message> | ((previous: Message) => Partial<Message>);

export function applyMessagePatch(message: Message, patch: MessagePatch): Message {
  const resolved = typeof patch === "function" ? patch(message) : patch;
  return { ...message, ...resolved };
}
