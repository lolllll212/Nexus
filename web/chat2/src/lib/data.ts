import type {
  Capabilities,
  ChatSummary,
  ComposerMode,
  Message,
  ModelOption,
} from '../types';

export const MODELS: ModelOption[] = [
  {
    id: "nexus-core",
    name: "Nexus Core",
    provider: "Nexus",
    description: "The balanced default for reasoning, tools and long context.",
    speed: "512 tok/s",
    context: "128K",
    monogram: "N",
    tone: "coral",
    tags: ["Reasoning", "Tools", "Vision"],
    recommended: true,
  },
  {
    id: "llama-3.3-70b",
    name: "Llama 3.3 70B",
    provider: "Groq",
    description: "Everyday answers with instant time-to-first-token.",
    speed: "394 tok/s",
    context: "128K",
    monogram: "L",
    tone: "violet",
    tags: ["Fast", "General", "Tools"],
  },
  {
    id: "llama-3.1-8b",
    name: "Llama 3.1 8B",
    provider: "Groq",
    description: "Low-latency drafts and quick lookups. Very fast.",
    speed: "1,180 tok/s",
    context: "128K",
    monogram: "L",
    tone: "mint",
    tags: ["Fastest", "Light", "Chat"],
  },
  {
    id: "qwen-3-32b",
    name: "Qwen 3 32B",
    provider: "Nexus",
    description: "Careful analysis, synthesis and research-heavy work.",
    speed: "286 tok/s",
    context: "128K",
    monogram: "Q",
    tone: "amber",
    tags: ["Research", "Analysis", "Reasoning"],
  },
  {
    id: "nemotron-70b",
    name: "Nemotron 70B",
    provider: "NVIDIA NIM",
    description: "Technical depth for architecture and code review.",
    speed: "212 tok/s",
    context: "128K",
    monogram: "N",
    tone: "graphite",
    tags: ["Code", "Deep", "Technical"],
  },
];

export const DEFAULT_CAPABILITIES: Capabilities = {
  webSearch: true,
  codeExecution: true,
  deepResearch: true,
  memory: true,
  extendedThinking: true,
  artifacts: true,
  voiceReplies: false,
};

export const COMPOSER_MODES: {
  id: Exclude<ComposerMode, "auto">;
  label: string;
  short: string;
  description: string;
  placeholder: string;
}[] = [
  {
    id: "research",
    label: "Deep research",
    short: "Research",
    description: "Crawl, corroborate and cite across the web",
    placeholder: "What should Nexus research for you?",
  },
  {
    id: "image",
    label: "Create image",
    short: "Image",
    description: "Turn a prompt into an editorial visual",
    placeholder: "Describe the image you want to create…",
  },
  {
    id: "search",
    label: "Search memory",
    short: "Search",
    description: "Search the web and your cognitive memory",
    placeholder: "Search your memory and the web for…",
  },
  {
    id: "music",
    label: "Create music",
    short: "Music",
    description: "Compose a short generative audio stem",
    placeholder: "Describe a mood, tempo or scene for the music…",
  },
];

export const SUGGESTIONS = [
  {
    id: "research",
    label: "RESEARCH",
    title: "The state of small language models",
    description: "A cited brief on where sub-10B models are winning in production.",
    prompt:
      "Research the current state of small language models. Where are sub-10B models winning in production, and what should Nexus use?",
    tone: "violet" as const,
    icon: "telescope" as const,
  },
  {
    id: "build",
    label: "BUILD",
    title: "Scaffold a streaming API",
    description: "FastAPI + SSE, with a clean ports-and-adapters boundary.",
    prompt:
      "Scaffold a FastAPI streaming API for Nexus with SSE, hexagonal boundaries, and a test plan.",
    tone: "coral" as const,
    icon: "blocks" as const,
  },
  {
    id: "code",
    label: "CODE",
    title: "Review my async pipeline",
    description: "Find race conditions and make retries safely idempotent.",
    prompt:
      "Review this async Python pipeline for race conditions and make the retries idempotent. Explain your reasoning.",
    tone: "mint" as const,
    icon: "code" as const,
  },
  {
    id: "create",
    label: "CREATE",
    title: "Design a NIX-7 launch poster",
    description: "Warm, editorial, and just a little bit cosmic.",
    prompt:
      "Make an image: a warm editorial launch poster for NIX-7, the Nexus robot companion. Coral gradients, cream paper, and subtle orbital lines.",
    tone: "amber" as const,
    icon: "sparkles" as const,
  },
];

export const PROMPT_LIBRARY = [
  {
    category: "Engineering",
    title: "Architecture review",
    prompt:
      "Review this system architecture for Nexus. Identify the three highest-leverage improvements, then write the smallest safe implementation plan.",
  },
  {
    category: "Engineering",
    title: "Debug a failing test",
    prompt:
      "Help me debug a flaky async test. Ask for the traceback, then work from the smallest reproducible case and explain each hypothesis.",
  },
  {
    category: "Research",
    title: "Evidence-backed brief",
    prompt:
      "Build an evidence-backed brief on this topic. Separate confirmed facts from plausible claims, surface disagreements between sources, and cite everything.",
  },
  {
    category: "Research",
    title: "Decision memo",
    prompt:
      "Write a one-page decision memo comparing our options. Include a recommendation, the strongest counterargument, and what would change my mind.",
  },
  {
    category: "Creative",
    title: "Brand direction",
    prompt:
      "Create three distinct art directions for the Nexus brand. Each should include a palette, typography direction, motion idea, and one line of copy.",
  },
  {
    category: "Product",
    title: "Pressure-test a spec",
    prompt:
      "Pressure-test this product spec. Name the riskiest assumption, the missing user, and the cheapest experiment we can run this week.",
  },
];

const now = Date.now();
const MIN = 60_000;
const HOUR = 3_600_000;
const DAY = 86_400_000;

function stamp(ms: number) {
  return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function message(partial: Partial<Message> & Pick<Message, "id" | "role" | "content">): Message {
  return {
    createdAt: stamp(now - HOUR),
    status: "complete",
    ...partial,
  };
}

const ragAnswer = `## A retrieval spine for Nexus


The clean split is **Cortex for the live request** and **Subcortex for everything asynchronous**. Keep the hot path small, and move enrichment off it.

1. **Ingest asynchronously.** Normalize source files, chunk on semantic boundaries (600–900 tokens with overlap), then write raw passages into \`documents\`.
2. **Index twice.** BM25 in Postgres for exact terms, Qdrant with hybrid dense + sparse vectors for meaning. Store a shared \`passage_id\`.
3. **Retrieve wide, rerank narrow.** Pull 40 candidates with reciprocal rank fusion, rerank to 8 with a cross-encoder, then pack context with source metadata.
4. **Cite by construction.** Every passage carries \`source_id\`, offsets, and a content hash. The answer can only cite passages that entered the context window.

\`\`\`python
async def retrieve(query: str, limit: int = 8) -> list[Passage]:
    candidates = await asyncio.gather(
        lexical_store.search(query, k=24),
        vector_store.search(query, k=32),
    )
    fused = reciprocal_rank_fusion(*candidates)
    passages = await reranker.rank(query, fused[:40])
    return pack_context(passages, budget_tokens=6_000)[:limit]
\`\`\`

> **Nexus take:** make the index a *projection*, never the source of truth. Re-indexing should be a replayable background job, not a chat-blocking migration.

### The non-negotiables
- Idempotency keys on every ingest job.
- A \`freshness_ms\` field surfaced next to each citation.
- Eval the retriever separately from the generator — recall@8 before answer quality.`;

const vectorAnswer = `Think of a library where the books aren't shelved alphabetically — they're shelved **by meaning**.

A regular search matches words. A vector search turns each sentence into a long list of numbers (an **embedding**) that captures what it means. Sentences about the same idea end up close together, even when they share no words.

| Regular search | Vector search |
| --- | --- |
| Matches "invoice" with "invoice" | Matches "invoice" with "bill for payment" |
| Fast and exact | Good with paraphrase and intent |
| Blind to synonyms | Needs an embedding model |

**The five-year-old version:** imagine a giant room with every note pinned to a wall. Notes about dogs sit together, notes about rockets sit together. When you ask a question, Nexus walks to the part of the room that *feels* like your question and reads the notes nearby.

The trick is the map. Nexus usually combines vector search with keyword search, then lets a reranker pick the truly useful notes.`;

const groqAnswer = `The useful distinction isn't "LPU vs GPU" in the abstract — it's **latency under a token-streaming workload**.

| | Groq LPU | GPU (H100 class) |
| --- | --- | --- |
| Strength | Very low, predictable token latency | Massive throughput, flexible precision |
| Weak spot | Smaller memory footprint | Queueing and batching add latency variance |
| Feels like | Instant typing | Fast, but with more jitter |
| Best for | Chat, agents, voice | Training, long-context, large batches |

For a chat product, **time-to-first-token and inter-token variance** matter more than peak FLOPS. Users feel stalls; they barely notice 40 fewer tokens per second.

> The honest answer: measure p50 **and p95** on your own prompts. Use the fastest provider you can afford for the interactive loop, and batch the expensive background work elsewhere.`;

function seedAssistant(content: string, extra: Partial<Message> = {}): Message {
  return message({
    id: `seed-a-${Math.random().toString(36).slice(2, 8)}`,
    role: "assistant",
    content,
    model: "Nexus Core",
    provider: "Nexus",
    latency: "0.22s",
    tokens: 840,
    ...extra,
  });
}

export const SEED_CHATS: ChatSummary[] = [
  {
    id: "chat-rag",
    title: "Design a RAG pipeline for Nexus",
    group: "Today",
    updatedAt: now - 2 * MIN,
    preview: "A retrieval spine for the Cortex and Subcortex…",
  },
  {
    id: "chat-vector",
    title: "Explain vector search like I'm five",
    group: "Today",
    updatedAt: now - 26 * MIN,
    preview: "A library where books are shelved by meaning…",
  },
  {
    id: "chat-groq",
    title: "Groq LPU vs GPU inference",
    group: "Today",
    updatedAt: now - 1.4 * HOUR,
    preview: "Latency under a token-streaming workload…",
  },
  {
    id: "chat-hex",
    title: "Review my hexagonal refactor",
    group: "Yesterday",
    updatedAt: now - DAY - HOUR,
    preview: "Ports, adapters, and the boundaries that matter…",
  },
  {
    id: "chat-sql",
    title: "SQL window functions cheat sheet",
    group: "Yesterday",
    updatedAt: now - DAY - 4 * HOUR,
    preview: "The three clauses that explain 80% of use cases…",
  },
  {
    id: "chat-launch",
    title: "Draft a launch narrative for Q3",
    group: "Yesterday",
    updatedAt: now - DAY - 7 * HOUR,
    preview: "Lead with the operator, not the model…",
  },
  {
    id: "chat-copy",
    title: "NIX-7 onboarding copy",
    group: "Previous 7 days",
    updatedAt: now - 3 * DAY,
    preview: "Friendly, precise, never cute at the expense of clarity…",
  },
  {
    id: "chat-bench",
    title: "Benchmark Qdrant vs pgvector",
    group: "Previous 7 days",
    updatedAt: now - 5 * DAY,
    preview: "Start with the query mix, not the vendor chart…",
  },
];

export const SEED_THREADS: Record<string, Message[]> = {
  "chat-rag": [
    message({
      id: "u-rag",
      role: "user",
      content:
        "Design a RAG pipeline for Nexus. Keep it fast, cite everything, and make sure the Subcortex can re-index without blocking chat.",
      createdAt: stamp(now - 4 * MIN),
    }),
    seedAssistant(ragAnswer, {
      createdAt: stamp(now - 2 * MIN),
      thinking: [
        "Separated the live chat path from background index maintenance",
        "Checked the dual-loop constraint: Cortex latency vs Subcortex replayability",
        "Chose hybrid retrieval with reciprocal rank fusion, then reranking",
      ],
      toolCalls: [
        {
          id: "t-rag-1",
          kind: "memory",
          label: "Searched cognitive memory",
          detail: "12 passages from the architecture workspace",
          duration: "0.3s",
        },
        {
          id: "t-rag-2",
          kind: "code",
          label: "Validated the retrieval sketch",
          detail: "Python · asyncio · 0 errors",
          duration: "0.8s",
        },
      ],
      followUps: ["Show the Qdrant collection schema", "How should I evaluate recall?"],
      tokens: 1482,
    }),
  ],
  "chat-vector": [
    message({
      id: "u-vec",
      role: "user",
      content: "Explain vector search like I'm five.",
      createdAt: stamp(now - 30 * MIN),
      status: "complete",
    }),
    seedAssistant(vectorAnswer, {
      createdAt: stamp(now - 26 * MIN),
      tokens: 612,
      sources: [
        {
          title: "What is vector search?",
          domain: "qdrant.tech",
          url: "https://qdrant.tech/documentation/concepts/search/",
        },
      ],
    }),
  ],
  "chat-groq": [
    message({
      id: "u-groq",
      role: "user",
      content: "Groq LPU vs GPU inference — what actually matters for a chat product?",
      createdAt: stamp(now - 2 * HOUR),
    }),
    seedAssistant(groqAnswer, {
      createdAt: stamp(now - 1.4 * HOUR),
      model: "Llama 3.3 70B",
      provider: "Groq",
      latency: "0.14s",
      tokens: 524,
      toolCalls: [
        {
          id: "t-groq-1",
          kind: "search",
          label: "Searched the web",
          detail: "4 queries · 11 sources read",
          duration: "1.1s",
        },
      ],
    }),
  ],
  "chat-hex": [
    message({
      id: "u-hex",
      role: "user",
      content: "Review my hexagonal architecture refactor plan for the Cortex module.",
      createdAt: stamp(now - DAY - 2 * HOUR),
    }),
    seedAssistant(
      `## The boundary is in the right place

Your three ports are sensible: \`LLMPort\`, \`MemoryPort\`, and \`ResearchPort\`. Two things would make the refactor safer:

1. **Keep the use case the only orchestrator.** Adapters should never call each other. Today, \`NimAdapter\` reaches into \`QdrantAdapter\` for context — invert that through the port.
2. **Model failures as values, not exceptions.** A degraded research provider is a normal state. Return \`ResearchResult.degraded(reason)\` so the Cortex can decide to continue with a local grounding source.

\`\`\`python
@dataclass(frozen=True)
class ResearchResult:
    findings: list[Finding]
    provenance: Literal["live", "local-grounding", "primer"]
    degraded: bool = False
\`\`\`

Migrate in slices: extract the port, wrap the existing adapter, ship. Don't rewrite the domain layer in the same change.`,
      {
        createdAt: stamp(now - DAY - HOUR),
        thinking: ["Mapped the current adapters to the three proposed ports", "Looked for hidden cross-adapter dependencies"],
        tokens: 706,
        followUps: ["Draft the migration slices", "Show the fixture-based port tests"],
      },
    ),
  ],
  "chat-sql": [
    message({
      id: "u-sql",
      role: "user",
      content: "Give me a SQL window functions cheat sheet with the ones I'll actually use.",
      createdAt: stamp(now - DAY - 5 * HOUR),
    }),
    seedAssistant(
      `## The 80/20 of window functions

A window function computes across a set of rows **without collapsing them** like \`GROUP BY\` does.

\`\`\`sql
SELECT
  user_id,
  created_at,
  amount,
  SUM(amount) OVER (PARTITION BY user_id)          AS lifetime_value,
  ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY created_at DESC) AS recency_rank,
  LAG(amount) OVER (PARTITION BY user_id ORDER BY created_at)        AS previous_amount
FROM orders;
\`\`\`

| Need | Use |
| --- | --- |
| Top N per group | \`ROW_NUMBER()\` |
| Running total | \`SUM() OVER (ORDER BY …)\` |
| Previous value | \`LAG()\` / \`LEAD()\` |
| Percent of parent | \`amount / SUM(amount) OVER (PARTITION BY …)\` |

One rule worth memorizing: **you can't filter on a window alias in the same \`WHERE\`**. Use a CTE, then filter the ranked result.`,
      {
        createdAt: stamp(now - DAY - 4 * HOUR),
        tokens: 488,
      },
    ),
  ],
  "chat-launch": [
    message({
      id: "u-launch",
      role: "user",
      content: "Draft a launch narrative for Q3. Nexus should feel like a second brain, not another chatbot.",
      createdAt: stamp(now - DAY - 8 * HOUR),
    }),
    seedAssistant(
      `## Position against forgetting, not against chat

### The narrative
Most AI tools are stateless visitors. You explain yourself, get an answer, and start over. **Nexus is built around continuity** — a Cortex that thinks with you and a Subcortex that remembers, connects, and quietly improves in the background.

### Three proof beats
1. **It remembers the work, not just the words.** Walk into a thread with your architecture decisions already loaded.
2. **It can show its work.** Every research claim traces back to a source; every tool call leaves a receipt.
3. **It gets faster as the context compounds.** Memory isn't a settings toggle — it's the product.

**Launch line:** *Nexus is the workspace that remembers what you're building.*

Keep the robot companion as a supporting character, never the hero. The operator is the hero.`,
      {
        createdAt: stamp(now - DAY - 7 * HOUR),
        model: "Qwen 3 32B",
        provider: "Nexus",
        tokens: 638,
      },
    ),
  ],
  "chat-copy": [
    message({
      id: "u-copy",
      role: "user",
      content: "Write onboarding copy for NIX-7. Friendly, precise, never cute at the expense of clarity.",
      createdAt: stamp(now - 3 * DAY - HOUR),
    }),
    seedAssistant(
      `## Three lines that do the work

**First run**
> Hi, I'm NIX-7. I live in the corner of your workspace. Ask me anything, or point me at something that needs fixing.

**When a long task starts**
> I've got it from here. You'll see each step as I go — nothing runs without a receipt.

**When Nexus needs a decision**
> I found two believable answers. Here's the evidence for each. Which one should I trust?

The voice rule: **warm in the greeting, exact everywhere else.** No mascot sounds, no exclamation marks in system messages, no jokes about failure.`,
      {
        createdAt: stamp(now - 3 * DAY),
        model: "Nexus Core",
        tokens: 420,
      },
    ),
  ],
  "chat-bench": [
    message({
      id: "u-bench",
      role: "user",
      content: "Benchmark Qdrant vs pgvector for a 5M passage knowledge base.",
      createdAt: stamp(now - 5 * DAY - 2 * HOUR),
    }),
    seedAssistant(
      `## Start with the query mix, not the vendor chart

At **5M passages**, both systems will fit on a single well-sized node. The decision is about operating surface, not raw speed.

| | Qdrant | pgvector |
| --- | --- | --- |
| Retrieval quality controls | Strong hybrid, filters, quantization | Improving; HNSW + filters |
| Operational cost | One more service | Already in Postgres |
| Scale ceiling | Purpose-built | Needs partitioning sooner |
| Team velocity | New client + deploy | SQL you already write |

**Benchmark recipe:** sample 1,000 real queries, measure recall@10 against exact search, then p50/p95 latency at your expected QPS with the same filters. Include the cost of a **re-index** — that's where teams get surprised.

> Default recommendation: pgvector until retrieval is a product differentiator or p95 breaches your budget. Then move the retrieval adapter, not the whole memory layer.`,
      {
        createdAt: stamp(now - 5 * DAY),
        tokens: 756,
        toolCalls: [
          {
            id: "t-bench-1",
            kind: "search",
            label: "Searched the web",
            detail: "6 queries · 18 sources read",
            duration: "1.7s",
          },
        ],
      },
    ),
  ],
};

/**
 * Topic-aware knowledge replies. These keep the demo genuinely useful when a
 * visitor asks one of the workspace's favourite questions, rather than falling
 * back to generic filler.
 */
export const KNOWLEDGE_REPLIES: {
  id: string;
  pattern: RegExp;
  content: string;
  followUps: string[];
  sources?: { title: string; domain: string; url: string }[];
}[] = [
  {
    id: "rag",
    pattern: /\b(rag|retrieval[- ]augmented|hybrid retrieval|re-?index|rerank(ing|er)?)\b/i,
    content: ragAnswer,
    followUps: ["Show the Qdrant collection schema", "How should I evaluate recall?", "Draft the ingest job"],
  },
  {
    id: "vector",
    pattern: /\b(vector search|embeddings?|semantic search|nearest neighbou?r)\b/i,
    content: vectorAnswer,
    followUps: ["Show me HNSW in plain English", "Qdrant or pgvector for 5M notes?"],
    sources: [
      {
        title: "What is vector search?",
        domain: "qdrant.tech",
        url: "https://qdrant.tech/documentation/concepts/search/",
      },
    ],
  },
  {
    id: "inference",
    pattern: /\b(groq|lpu|gpu inference|tokens? per second|time[- ]to[- ]first[- ]token|latency)\b/i,
    content: groqAnswer,
    followUps: ["Draft the benchmark harness", "Which provider should Nexus default to?"],
    sources: [
      {
        title: "Groq inference documentation",
        domain: "console.groq.com",
        url: "https://console.groq.com/docs",
      },
      {
        title: "Nexus Cortex architecture",
        domain: "github.com",
        url: "https://github.com/lolllll212/Nexus",
      },
    ],
  },
];
