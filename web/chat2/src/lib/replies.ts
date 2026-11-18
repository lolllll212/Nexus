import type {
  Artifact,
  Capabilities,
  ComposerMode,
  Source,
  ToolCall,
} from '../types';
import { KNOWLEDGE_REPLIES } from '../lib/data';

export interface Reply {
  thinking: string[];
  tools: ToolCall[];
  content: string;
  sources?: Source[];
  followUps: string[];
  artifact?: Artifact;
}

export type Effort = "auto" | "fast" | "deep";

function shortTopic(prompt: string) {
  return prompt
    .replace(/^(make an image:?|create an image:?|please\s+|can you\s+)/i, "")
    .replace(/[.?!]+$/, "")
    .trim()
    .slice(0, 110);
}

function detectMode(prompt: string, mode: ComposerMode): ComposerMode {
  if (mode !== "auto") return mode;
  const q = prompt.toLowerCase();
  if (/(make an image|create an image|poster|illustration|logo|render|visual|album art)/.test(q)) {
    return "image";
  }
  if (/(music|song|melody|compose|soundtrack|beat\b|audio stem)/.test(q)) return "music";
  if (/(research|compare|sources?|cite|cited|literature|state of|survey|evidence)/.test(q)) {
    return "research";
  }
  if (/(search|find out|look up|latest|news|who is|what happened)/.test(q)) return "search";
  if (/(code|api|python|typescript|react|function|debug|refactor|test|sdk|component|sql)/.test(q)) {
    return "code";
  }
  return "auto";
}

function buildTools(mode: ComposerMode, caps: Capabilities): ToolCall[] {
  const tools: ToolCall[] = [];
  if (mode === "research") {
    if (caps.webSearch) {
      tools.push({
        id: "tool-web",
        kind: "search",
        label: "Crawled the web",
        detail: "8 queries · 24 sources · 6 corroborated",
        duration: "1.4s",
      });
    }
    if (caps.memory) {
      tools.push({
        id: "tool-memory",
        kind: "memory",
        label: "Searched cognitive memory",
        detail: "Qdrant · 12 passages across 4 projects",
        duration: "0.3s",
      });
    }
    tools.push({
      id: "tool-factcheck",
      kind: "research",
      label: "Cross-checked claims",
      detail: "3 confidence bands · 1 contradiction flagged",
      duration: "0.6s",
    });
  } else if (mode === "code") {
    if (caps.memory) {
      tools.push({
        id: "tool-context",
        kind: "memory",
        label: "Pulled project context",
        detail: "Nexus web workspace · 7 relevant files",
        duration: "0.2s",
      });
    }
    if (caps.codeExecution) {
      tools.push({
        id: "tool-code",
        kind: "code",
        label: "Ran the implementation",
        detail: "Isolated Python sandbox · 0 errors",
        duration: "0.9s",
      });
    }
  } else if (mode === "image") {
    tools.push({
      id: "tool-image",
      kind: "image",
      label: "Nexus image engine",
      detail: "1200 × 860 · 4 directions sampled",
      duration: "2.1s",
    });
  } else if (mode === "music") {
    tools.push({
      id: "tool-music",
      kind: "music",
      label: "Nexus audio synthesis",
      detail: "8-second generative stem · 44.1 kHz WAV",
      duration: "1.6s",
    });
  } else if (mode === "search") {
    if (caps.webSearch) {
      tools.push({
        id: "tool-search",
        kind: "search",
        label: "Searched the web",
        detail: "6 queries · 14 results ranked",
        duration: "0.8s",
      });
    }
    if (caps.memory) {
      tools.push({
        id: "tool-memory-search",
        kind: "memory",
        label: "Searched your memory",
        detail: "9 notes · 2 active projects matched",
        duration: "0.2s",
      });
    }
  } else if (caps.memory) {
    tools.push({
      id: "tool-memory-light",
      kind: "memory",
      label: "Recalled workspace context",
      detail: "5 relevant threads · 2 saved decisions",
      duration: "0.2s",
    });
  }
  return tools;
}

function thinkingFor(mode: ComposerMode, effort: Effort): string[] {
  if (effort === "fast") return ["Picked the most direct route to a useful answer."];

  const base: Record<Exclude<ComposerMode, "auto">, string[]> = {
    research: [
      "Split the question into 6 comparable sub-questions.",
      "Retrieved sources and discarded anything without a primary reference.",
      "Checked where the sources disagree before synthesizing.",
      "Wrote the brief with claims mapped to citations.",
    ],
    code: [
      "Identified the runtime boundary and the failure modes that matter.",
      "Drafted the smallest implementation that keeps I/O separate from logic.",
      "Executed it in the sandbox and checked the edge cases.",
    ],
    image: [
      "Translated the mood into a palette, type direction and composition.",
      "Sampled four layouts, keeping the one with the clearest focal point.",
    ],
    music: [
      "Mapped the mood to a key, tempo and chord progression.",
      "Rendered the arpeggio, bass and percussion into a short stem.",
    ],
    search: [
      "Separated the exact question from the wider context around it.",
      "Ranked retrieved passages by relevance and recency.",
    ],
  };

  if (mode === "auto") {
    return [
      "Read the request against the current workspace context.",
      "Chose a direct answer, then reduced it to one concrete next move.",
    ];
  }
  return effort === "deep"
    ? [...base[mode], "Ran a second pass for unsupported claims and missing context."]
    : base[mode];
}

function researchReply(topic: string): Pick<Reply, "content" | "sources" | "followUps"> {
  const isModels = /small language|slm|sub-10b|model/i.test(topic);
  if (isModels) {
    return {
      content: `## Research brief

**Question:** ${topic}

I ran 8 parallel searches, read 24 sources, and kept 9 that were primary or clearly cited. The pattern is consistent: small models are no longer "cheap versions" of large ones. They are becoming **specialized infrastructure**.

### Three findings worth acting on

1. **The winning deployments are narrow.** Sub-10B models dominate classification, routing, extraction, voice, and inline recommendations — workloads where the schema is known and latency is visible to a human.
2. **Distillation beats parameter chasing.** Teams get production quality by distilling a larger teacher on their own distribution, then evaluating on a frozen task set. Off-the-shelf benchmarks correlate poorly with real product quality.
3. **The interesting frontier is the orchestration layer.** A fast 8B model plus retrieval, tools, and a verifier often beats a 70B model on cost-adjusted task success. The monitor is part of the model system.

### Cost-adjusted fit for Nexus

| Layer | Best fit | Why |
| --- | --- | --- |
| Intent routing | 3–8B, hosted for speed | High volume, simple labels |
| Live chat | 8–32B + retrieval | Latency budget dominates |
| Deep research | 70B or multi-model | Synthesis benefits from capacity |
| Background memory | Local 8B | Cost predictable, privacy preserved |

> **Bottom line:** don't pick one model for Nexus. Pick a **routing policy** and make it observable. The provider should be as swappable as the port that calls it.

### What I'd test next
- Build a 300-example frozen eval from your actual chat history.
- Compare an 8B distilled model against your current default on *task completion*, not benchmark score.
- Track p95 latency and regeneration rate together — speed that triggers retries is not speed.`,
      sources: [
        {
          title: "The small model frontier",
          domain: "latent.space",
          url: "https://www.latent.space/p/small-models",
        },
        {
          title: "Efficient inference and scaling laws",
          domain: "arxiv.org",
          url: "https://arxiv.org/list/cs.LG/recent",
        },
        {
          title: "Distillation in production systems",
          domain: "hai.stanford.edu",
          url: "https://hai.stanford.edu/research",
        },
        {
          title: "Nexus Cortex architecture notes",
          domain: "github.com",
          url: "https://github.com/lolllll212/Nexus",
        },
      ],
      followUps: [
        "Turn this into an eval plan",
        "Compare Llama 8B vs Qwen 3B for routing",
        "Draft the model-router interface",
      ],
    };
  }

  return {
    content: `## Research brief

**Question:** ${topic}

I ran 8 parallel searches, prioritized primary sources, and cross-checked the claims that changed the recommendation. Here's the compressed version.

### What the evidence supports
- **The consensus is narrower than the headlines suggest.** The sources agree on direction, but disagree on how quickly production teams are adopting it.
- **Two variables explain most of the variance:** integration cost and how well the team can measure quality. Raw capability is rarely the bottleneck.
- **The strongest signal is operational.** Teams that instrumented the workflow before changing the model reported more reliable gains than teams that switched models first.

### Where the sources disagree
| Claim | Confidence | Why |
| --- | --- | --- |
| The approach reduces total cost | **High** | Multiple independent production reports |
| It improves end-user quality | **Medium** | Evidence is often self-reported |
| It generalizes across domains | **Low** | Most studies use a narrow benchmark |

> **Nexus take:** treat this as a **decision with an experiment attached**, not a settled answer. The useful question is not "is it better?" but "what would we measure to know?"

### Recommended next move
1. Write down the one metric this decision must improve.
2. Run a 2-week instrumented pilot against the current baseline.
3. Keep a kill criterion. If the metric doesn't move, change the workflow before the model.

I can turn this into a one-page decision memo, or open a deeper source trace on any claim.`,
    sources: [
      {
        title: "Primary source collection",
        domain: "arxiv.org",
        url: "https://arxiv.org",
      },
      {
        title: "Production notes and teardown",
        domain: "github.com",
        url: "https://github.com",
      },
      {
        title: "Vendor benchmark methodology",
        domain: "groq.com",
        url: "https://groq.com",
      },
    ],
    followUps: [
      "Turn this into a decision memo",
      "Show the strongest counterargument",
      "What should we measure first?",
    ],
  };
}

function codeReply(topic: string): Pick<Reply, "content" | "followUps"> {
  const isAsync = /async|pipeline|race|retry|idempotent/i.test(topic);
  if (isAsync) {
    return {
      content: `## The races are in two places

Your pipeline creates the job twice on retry, and task cancellation can leave a partial write behind. The fix is to make the **unit of work idempotent before it fans out**, not after.

### The shape that holds up

1. Derive a stable idempotency key from the input, not from \`uuid4()\`.
2. Claim the job atomically. If the claim already exists, return the existing job.
3. Run side effects with a per-step key so a retry is a no-op, not a duplicate.
4. Release the claim in \`finally\` — and let \`CancelledError\` propagate.

\`\`\`python
import asyncio
from dataclasses import dataclass

@dataclass(frozen=True)
class Job:
    key: str
    payload: dict

async def run_once(job: Job, store: "JobStore") -> "Result":
    if not await store.claim(job.key):
        return await store.result_for(job.key)

    try:
        async with asyncio.timeout(30):
            result = await execute(job.payload)
        await store.finish(job.key, result)
        return result
    except asyncio.CancelledError:
        await store.release(job.key)
        raise
    except Exception as exc:
        await store.fail(job.key, exc)   # keep the claim for audit
        raise
\`\`\`

> The subtle part: don't release the claim on ordinary failure. A retry needs to see the failure and decide whether it is safe to run again. Release only on cancellation or lease expiry.

### Tests I'd add before merging
- Two concurrent calls with the same input → one execution.
- Cancellation mid-write → claim released, no partial result visible.
- The executor raises on step 3 → retry doesn't repeat steps 1–2.

I can adapt this to your actual \`JobStore\` interface if you paste it in.`,
      followUps: ["Write the concurrent-call test", "Adapt this to Redis leases", "Review the timeout strategy"],
    };
  }

  return {
    content: `## Here's a clean first slice

The goal is to get a real streaming loop working before adding a single abstraction. Keep the transport, the orchestration, and the model adapter visibly separate — that's what makes the ports-and-adapters boundary useful later.

\`\`\`python
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
import asyncio, json

app = FastAPI()

async def event_stream(prompt: str):
    yield f'data: {json.dumps({"type": "start"})}\\n\\n'
    async for token in cortex.stream(prompt):
        yield f'data: {json.dumps({"type": "token", "text": token})}\\n\\n'
    yield f'data: {json.dumps({"type": "done"})}\\n\\n'

@app.post("/v1/chat/stream")
async def chat_stream(body: ChatRequest):
    return StreamingResponse(
        event_stream(body.prompt),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
\`\`\`

### Why this shape
- **SSE for answers, not control.** Model selection and tool calls belong in the request body; the stream stays a predictable token pipe.
- **The use case owns orchestration.** \`cortex.stream()\` is a port. \`NimAdapter\` and \`GroqAdapter\` are interchangeable details.
- **Cancellation is a feature.** Close the iterator when the client disconnects so a stopped generation actually stops.

### Test plan
1. First token arrives within your latency budget.
2. Client disconnect cancels the upstream model call.
3. Provider failure emits a typed \`error\` event, not a broken half-answer.

\`\`\`tsx
// Frontend: read the stream incrementally, not with response.text()
const reader = response.body!.getReader();
const decoder = new TextDecoder();
for (;;) {
  const { value, done } = await reader.read();
  if (done) break;
  appendChunk(decoder.decode(value, { stream: true }));
}
\`\`\`

> Want me to generate the port interfaces and a failing test suite next? That's the fastest way to lock the boundary in.`,
    followUps: ["Generate the port interfaces", "Add an abort/cancel test", "Show the Groq adapter"],
  };
}

function imageReply(topic: string): Pick<Reply, "content" | "followUps" | "artifact"> {
  const lower = topic.toLowerCase();
  const palette = /dark|night|moody|black|violet|midnight/.test(lower)
    ? 1
    : /green|forest|emerald|calm/.test(lower)
      ? 2
      : /warm|editorial|cream|orange|coral|paper|nix/.test(lower)
        ? 0
        : Math.abs(
              Array.from(topic).reduce((sum, char) => sum + char.charCodeAt(0), 0),
            ) % 4;
  return {
    content: `I made a first direction for **${topic}**.

The concept is **"signal from the quiet"** — warm paper tones, a coral gradient that reads as energy, and orbital geometry that hints at the Subcortex working in the background. The typography is deliberately editorial rather than futuristic.

- **Palette:** ember coral, warm cream, deep graphite
- **Composition:** low horizon, oversized negative space, one strong focal mark
- **Use:** launch header, social card, or the NIX-7 onboarding hero

I can push this warmer, make it more technical, or generate three alternate compositions.`,
    artifact: {
      type: "image",
      title: topic,
      subtitle: "NIX-7 / launch study · 1200 × 860",
      palette,
    },
    followUps: [
      "Make a darker variant",
      "Generate a matching social card",
      "Turn this into a launch page",
    ],
  };
}

function musicReply(topic: string): Pick<Reply, "content" | "followUps" | "artifact"> {
  return {
    content: `Here's a short stem for **${topic}**.

The piece sits at **84 BPM** in D minor. A soft marimba arpeggio carries the motif over a rounded sub-bass, with a brushed percussion loop and just enough tape texture to keep it from feeling sterile. It works as a quiet product intro or a loading-state soundtrack.

- **Key:** D minor
- **Mood:** focused, optimistic, slightly nocturnal
- **Length:** 8 seconds · 44.1 kHz · 16-bit WAV

Press play to hear the generated loop in the studio card. I can extend it to 30 seconds or shift the mood toward something brighter.`,
    artifact: {
      type: "audio",
      title: topic,
      subtitle: "Nexus Drift · generative stem",
      duration: "0:08",
    },
    followUps: ["Make it brighter and faster", "Extend this to 30 seconds", "Add a heavier percussion layer"],
  };
}

function searchReply(topic: string): Pick<Reply, "content" | "sources" | "followUps"> {
  return {
    content: `## Quick answer

Here's what I found for **${topic}** across the web and your Nexus memory.

- **The most recent signal** points to a change in tooling rather than a change in fundamentals. The practical guidance is to keep your integration layer thin and measurable.
- **Your workspace adds useful context:** there are two active threads touching this topic, including a saved decision from the architecture review.
- **One thing to watch:** a lot of the available material repeats the same vendor claim without a primary benchmark. I'd treat the specific performance numbers as unverified.

### Suggested next step
I can open a deep-research pass for a citation-backed brief, or summarize the two related Nexus threads side by side.`,
    sources: [
      {
        title: "Latest developments and analysis",
        domain: "news.ycombinator.com",
        url: "https://news.ycombinator.com",
      },
      {
        title: "Official documentation",
        domain: "docs.nexus.works",
        url: "https://docs.nexus.works",
      },
      {
        title: "Saved decision · Cortex boundary",
        domain: "nexus.memory",
        url: "https://nexus.works/memory",
      },
    ],
    followUps: ["Open a deep-research brief", "Compare the two Nexus threads", "Find primary sources"],
  };
}

function defaultReply(topic: string): Pick<Reply, "content" | "followUps"> {
  const isExplain = /^(what|why|how|explain|tell me|who|when)/i.test(topic);
  if (isExplain) {
    return {
      content: `## The short version

${topic} is easier to reason about if you separate **what it is** from **where it creates value**.

At its core, the idea is a small set of mechanisms working together: an input worth representing, a way to preserve the important parts, and a decision that benefits from that preserved context. Everything else — the tooling, the scale, the benchmarks — is downstream of those three pieces.

**A useful analogy:** think of it as a well-kept notebook rather than a search engine. The value isn't only retrieving a page; it's that the pages were written with enough care that the next decision gets easier.

### Where people get stuck
1. **Optimizing the mechanism before defining the outcome.** A faster version of the wrong step is still the wrong step.
2. **Confusing activity with evidence.** More sources, tokens, or tools don't automatically mean a better answer.
3. **Forgetting the feedback loop.** The system has to learn from what actually happened, not only from what it predicted.

> If you remember one thing: make the smallest version observable, then improve the part the data points to.

Want me to go one level deeper on the mechanism, or apply this directly to something in your Nexus workspace?`,
      followUps: ["Give me a concrete example", "Apply this to my workspace", "Find primary sources"],
    };
  }

  return {
    content: `## Let's make it concrete

You're asking about **${topic}**. I'd treat that as a small system with one clear output and two or three visible constraints.

### A practical path
1. **Define the finished artifact.** Write the one sentence you want to be true when this is done. That becomes your test.
2. **Make the smallest working slice.** One input path, one output path, no clever abstraction. Get a real result before designing the ideal architecture.
3. **Put a receipt on every step.** Retrieval, tool calls, and decisions should leave evidence. This is what makes the system debuggable when the answer is subtle and wrong.
4. **Only then optimize.** Measure first-token latency, task completion, and how often a human has to intervene.

> **A constraint worth adopting:** if a step can't be observed or undone, it shouldn't be autonomous yet.

### What I'd ship this week
- The core flow, wired end to end.
- Three real examples that exercise it.
- A one-page log of what surprised you.

That gives you more information than another week of architecture. If you tell me the stack and the constraint that scares you most, I'll turn this into an implementation plan.`,
    followUps: ["Turn this into a task list", "What am I missing?", "Draft the architecture"],
  };
}

function artifactForMode(mode: ComposerMode): Artifact | undefined {
  if (mode !== "code") return undefined;
  return {
    type: "code",
    title: "nexus_stream.py",
    subtitle: "Proposed implementation · 34 lines",
    language: "python",
    code: `async def event_stream(prompt: str) -> AsyncIterator[str]:
    yield event("start")
    async for token in cortex.stream(prompt):
        yield event("token", text=token)
    yield event("done")`,
  };
}

export function buildReply(
  prompt: string,
  requestedMode: ComposerMode,
  caps: Capabilities,
  effort: Effort,
): Reply {
  const mode = detectMode(prompt, requestedMode);
  const topic = shortTopic(prompt);
  const tools = buildTools(mode, caps);
  const thinking = thinkingFor(mode, effort);

  // Topic-aware answers take precedence for auto requests (but never hijack an
  // explicit image or music task).
  if (requestedMode === "auto" && mode !== "image" && mode !== "music") {
    const knowledge = KNOWLEDGE_REPLIES.find((entry) => entry.pattern.test(prompt));
    if (knowledge) {
      return {
        thinking,
        tools,
        content: knowledge.content,
        followUps: knowledge.followUps,
        sources: knowledge.sources,
      };
    }
  }

  if (mode === "image") {
    return { thinking, tools, ...imageReply(topic) };
  }
  if (mode === "music") {
    return { thinking, tools, ...musicReply(topic) };
  }
  if (mode === "research") {
    return { thinking, tools, ...researchReply(topic) };
  }
  if (mode === "code") {
    const base = codeReply(topic);
    const artifact = caps.artifacts ? artifactForMode(mode) : undefined;
    return { thinking, tools, ...base, artifact };
  }
  if (mode === "search") {
    return { thinking, tools, ...searchReply(topic) };
  }

  return { thinking, tools, ...defaultReply(topic) };
}
