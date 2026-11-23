# NEXUS as an API

NEXUS exposes an **OpenAI-compatible HTTP surface**. Any client that already
speaks the OpenAI Chat Completions protocol - the official Python/JS SDK,
LangChain, LlamaIndex, Continue, Aider, a chat UI, a shell script - can point
at NEXUS and get the conscious loop instead of a bare language model.

```text
POST /v1/chat/completions   ->  a full conscious-loop turn
GET  /v1/models             ->  the models a client may ask for
```

The OpenAI shape is only the transport. Behind it, the same ReAct engine that
serves `/v1/chat` runs: NEXUS can search the web through its private
SearXNG instance, recall from its memory graph, call sandboxed tools, and
then answer. The response carries a `nexus` block saying which of those it
actually did.

## Quick start

Start the server:

```bash
uvicorn nexus.infrastructure.api.main:app --host 127.0.0.1 --port 8000
```

The key must be present in `NEXUS_API_KEYS` (see
[Architecture Map](architecture-map.md) for the ops variables). The local
development key is `sk-local-dev`:

```bash
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer sk-local-dev" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "nexus",
    "messages": [{"role": "user", "content": "Who is the principal of DAV School Jaddupur Bhabua?"}]
  }'
```

With the OpenAI SDK - only the `base_url` changes:

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://127.0.0.1:8000/v1",
    api_key="sk-local-dev",
)

completion = client.chat.completions.create(
    model="nexus",
    messages=[{"role": "user", "content": "Who is the principal of DAV School Jaddupur Bhabua?"}],
)

print(completion.choices[0].message.content)
print(completion.nexus)  # the NEXUS-specific metadata block
```

In JavaScript the same two changes apply - `baseURL` and `apiKey`:

```javascript
import OpenAI from "openai";

const client = new OpenAI({
  baseURL: "http://127.0.0.1:8000/v1",
  apiKey: "sk-local-dev",
});

const completion = await client.chat.completions.create({
  model: "nexus",
  messages: [{ role: "user", content: "Who is the principal of DAV School Jaddupur Bhabua?" }],
});
```

## The response

A standard Chat Completions body, plus one extra top-level key:

```json
{
  "id": "chatcmpl-8f0c...",
  "object": "chat.completion",
  "created": 1763625600,
  "model": "nexus",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "The principal of DAV School Jaddupur Bhabua is Rajesh Kumar Singh."
      },
      "finish_reason": "stop"
    }
  ],
  "usage": {"prompt_tokens": 125, "completion_tokens": 32, "total_tokens": 157},
  "nexus": {
    "session_id": "d290e414-c82d-435f-b9c5-40a121fc16a8",
    "tools_used": ["web_search"],
    "memories_recalled": 6,
    "thought_count": 2,
    "provider_model": "nvidia/nemotron-3.5-lightning-30b-a3b"
  }
}
```

| Field | Meaning |
|---|---|
| `nexus.session_id` | Send it back as `session_id` to continue the thread. |
| `nexus.tools_used` | The tools the brain actually called. |
| `nexus.memories_recalled` | How many memories were pulled into context. |
| `nexus.thought_count` | Reasoning steps taken. |
| `nexus.provider_model` | The provider model that produced the answer (when one is configured). |

`model` echoes what the client asked for. Ask for `nexus` to get the loop
itself; `GET /v1/models` lists the alternatives, including the configured
provider model.

## Keeping a conversation

OpenAI clients resend the whole history on every call, and NEXUS folds the
earlier turns into the message it reasons over. For a longer thread, the
cheaper option is to let NEXUS do the remembering - send the returned
`session_id` back:

```python
completion = client.chat.completions.create(
    model="nexus",
    messages=[{"role": "user", "content": "And who is the chairman?"}],
    extra_body={"session_id": completion.nexus["session_id"]},
)
```

`session_id`, `mode` and `effort` are NEXUS extensions. They are accepted as
top-level fields in the request body; OpenAI SDKs pass unknown fields through
`extra_body`.

| Field | Default | Effect |
|---|---|---|
| `session_id` | none | Continue an existing NEXUS thread. |
| `mode` | `"general"` | `"general"` or a coding focus such as `"python"`. |
| `effort` | `"auto"` | `"auto"`, `"fast"`, `"balanced"`, `"deep"`, `"max"`. |

A `system` (or `developer`) message becomes NEXUS's system prompt for the
turn.

## Streaming

Set `stream: true` and the response is Server-Sent Events in the OpenAI
dialect - `chat.completion.chunk` objects, terminated by `data: [DONE]`:

```python
stream = client.chat.completions.create(
    model="nexus",
    messages=[{"role": "user", "content": "Search for the school's latest news."}],
    stream=True,
)

for chunk in stream:
    if chunk.choices and chunk.choices[0].delta.content:
        print(chunk.choices[0].delta.content, end="", flush=True)
```

NEXUS's internal events - thoughts, tool calls, observations - have no
OpenAI equivalent, so they ride along in the chunk's `nexus.event` field
instead of being dropped. Clients that ignore unknown fields are unaffected;
clients that care can render the reasoning trace.

The final chunk carries `finish_reason: "stop"` and the `nexus` metadata
block, including the `session_id`.

## The shape of an answer

NEXUS answers in Markdown, and every answer is written to teach rather than
to just assert:

- **Example** - one concrete example per answer: a worked snippet, a sample
  command with its output, or the nearest analogous case. Code goes in
  fenced blocks with a language tag; structured data goes in tables.
- **Visual** - when the subject has a shape (a flow, an architecture, a
  request path, a state machine, a data layout), the answer carries a small
  ASCII diagram in a ` ```text ` fence, or a ` ```mermaid ` block for a real
  graph - a mermaid block renders as an image in markdown viewers.
- **Quick check** - when the answer teaches a concept, it ends with one
  self-check question and its answer (`**Q:** ... **A:** ...`).

The headings are fixed - `### Example`, `### Visual`, `### Quick check` - so a
client can style or skip them.

```markdown
The physics teacher at DAV School Jaddupur (Bhabua) is **Arvind Prajapati**.

### Example
A student asking *"who teaches physics in Grade 9?"* gets the same teacher:
Arvind Prajapati, who joined DAV in 2025.

### Quick check
**Q:** Which teacher is from Ayodhya?  **A:** Arvind Prajapati, the physics
teacher.
```

A one-line factual answer stays one line - the example is then one line too,
not a section.

## Authentication

The same contract as the rest of the NEXUS API:

- `Authorization: Bearer <key>` (the OpenAI standard), or
- `X-API-Key: <key>`.

The key must be listed in `NEXUS_API_KEYS`. An empty map is fail-closed -
every request gets 401. The per-identity rate limit and the per-tenant daily
quota that guard `/v1/chat` also guard this endpoint, because it runs the
same loop.

## What this endpoint is not

- **It is not a raw LLM passthrough.** A request here can trigger web
  searches, memory recalls and sandboxed code. Answers may therefore be
  slower than a plain completion, and `tools_used` is usually non-empty.
- **Tool calling is NEXUS's, not the client's.** The `tools` array in the
  request is accepted for compatibility, but the loop's tool selection is
  driven by NEXUS's own reasoning. `tool_choice` is honoured in the usual
  sense (`auto`, `none`, `required`).
- **`stream` is a real stream.** The SSE frames are emitted as the loop
  progresses, not buffered and replayed at the end.

## Other ways to reach the same brain

| Surface | Transport | Best for |
|---|---|---|
| `/v1/chat/completions` | HTTP, OpenAI shape | Any OpenAI client |
| `/v1/chat` | HTTP, NEXUS shape | Full control over effort, voice, artifacts |
| [`MCP Server`](mcp.md) | stdio, JSON-RPC | Claude Desktop, Claude Code, VS Code |

The [MCP guide](mcp.md) covers the same backend from a Claude client; the
[architecture map](architecture-map.md) lists every route module.

## Tests

`tests/unit/test_openai_compat_api.py` - 22 hermetic tests covering the
response shape, the metadata block, session handling, message splitting,
authentication, the model list and the streaming contract. The use case is
stubbed, so no LLM is called.
