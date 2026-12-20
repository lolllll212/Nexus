# Claude Capabilities (Public Knowledge)

**Source:** Anthropic public documentation and product announcements as of 2026.
**Note:** This is a reference for gap analysis; not derived from the NEXUS codebase.

## Core Model Capabilities

| Capability | Status | Details |
|------------|--------|---------|
| Extended thinking / reasoning | ✅ | `thinking` mode with visible chain-of-thought, configurable thinking budget |
| Long context | ✅ | 200k+ token context window |
| Native tool use | ✅ | Function calling with `tool_choice: required/none/auto/any`, parallel tool calls |
| Parallel tool execution | ✅ | Multiple independent tools called in a single turn |
| Vision / multimodal | ✅ | Native image understanding in model, no fallback needed |
| Code generation & analysis | ✅ | Strong coding performance, debug, refactor, explain |
| Computer use (agentic) | ✅ | Screen interaction, mouse, keyboard, desktop automation |
| Artifacts | ✅ | Interactive code execution with live preview, side-by-side view |
| Projects / knowledge bases | ✅ | Persistent project workspaces with uploaded file context |
| Citations / sources | ✅ | Automatic source attribution with quoted evidence |
| Streaming | ✅ | Token-by-token SSE streaming |
| JSON mode / structured output | ✅ | `response_format: { type: "json_object" }` |
| System prompt engineering | ✅ | Detailed system prompts, role definitions, behavior guidelines |
| Prompt caching | ✅ | Cache repeated context for cost/latency savings |
| Rate limit handling | ✅ | Exponential backoff, retry-after headers |
| Cost tracking | ✅ | Per-request token counting and cost estimation |

## API Features

| Feature | Status | Details |
|---------|--------|---------|
| Messages API | ✅ | `POST /v1/messages` with streaming and non-streaming |
| Tool definitions | ✅ | JSON Schema input schemas, `strict` mode |
| Tool choice | ✅ | `required`, `none`, `auto`, `any` |
| Max tokens | ✅ | Per-request token budget |
| Temperature | ✅ | 0-1 sampling control |
| Top-k / top-p | ✅ | Sampling controls |
| Stop sequences | ✅ | Custom stop tokens |
| Metadata | ✅ | Custom metadata per request |

## Safety & Moderation

| Feature | Status |
|---------|--------|
| Constitutional AI | ✅ Built-in safety training |
| Moderation API | ✅ Content filtering |
| Prompt injection resistance | ✅ System prompt protection |

## Integration Ecosystem

| Feature | Status |
|---------|--------|
| Claude Code (CLI) | ✅ Terminal-based agent with file access |
| Claude Desktop | ✅ Local app with MCP server support |
| Model Context Protocol (MCP) | ✅ Standard protocol for tool/model integration |
| Amazon Bedrock | ✅ AWS hosting option |
| Google Vertex AI | ✅ GCP hosting option |
