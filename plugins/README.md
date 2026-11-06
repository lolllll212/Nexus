# NEXUS Plugin System Contract

NEXUS plugins allow dynamic, decoupled extension of the conscious cortex's tool registry.

Plugins are pure Python packages or modules dropped into the configured plugins directory (`plugins/` by default).

---

## 1. Directory Structure

Each plugin lives either as a directory containing an `__init__.py` or as a standalone `.py` module:

```
plugins/
├── README.md
├── sample_text_tools/
│   └── __init__.py          # TOOLS: list[Tool], HANDLERS: dict[str, Callable]
├── math_tools/
│   └── __init__.py          # TOOLS: list[Tool], HANDLERS: dict[str, Callable]
└── knowledge_nexus/
    └── __init__.py          # TOOLS: list[Tool], HANDLERS: dict[str, Callable]
```

---

## 2. Plugin Contract

Every plugin module must export two top-level variables:

### `TOOLS: list[Tool]`
A list of `nexus.domain.entities.tool.Tool` instances declaring the tool identity and contracts:
- `id`: unique identifier string (e.g. `"math_statistics"`)
- `name`: human-readable name for LLM invocation
- `description`: prompt documentation describing what the tool does
- `input_schema`: `JSONSchema` defining expected parameters
- `output_schema`: `JSONSchema` defining output shape
- `status`: `ToolStatus.READY`

### `HANDLERS: dict[str, Callable]`
A dictionary mapping `tool.id` to an `async` callable:
```python
async def handler(params: dict[str, Any]) -> dict[str, Any]:
    ...
```

---

## 3. Registration and Lifecycle

1. **Discovery**: `PluginLoader` scans `plugins/` for package directories or `.py` files.
2. **Import**: Each module is loaded dynamically with an isolated namespace (`nexus_plugin_<name>`).
3. **Registration**: For each tool in `TOOLS`, the tool metadata is registered with the `ToolRegistry` port. Because the DI container builds its registry synchronously, `PluginLoader` calls the optional `register_sync(tool, allow_override=True)` adapter hook when one is available (`BuiltinToolRegistry` provides it). Registries without that hook still receive handlers with no registration, so a plugin tool is only executable against a sync-capable registry.
4. **Execution**: The associated async handler is wired into the `ToolExecutor`. `RegistryBackedToolExecutor` looks the tool up in the registry first, then dispatches the handler. When the ReAct loop, MCP or Swarm invokes a tool, the registered handler is executed safely.

---

## 4. Installed Plugins

- **`sample_text_tools`**:
  - `word_count`: Counts words, lines, and characters in a text block.
  - `capitalize`: Capitalizes each word in a string.
- **`math_tools`**:
  - `math_statistics`: Calculates count, mean, median, min, max, and variance for a list of numbers.
  - `prime_factors`: Computes the prime factorization of an integer >= 2.
  - `math_identity_catalog`, `math_identity_check`, `math_cross_epoch_map`, `math_paradigm_invent`, `math_paradigm_catalog`: exact identities, era bridges and paradigm solving.
- **`knowledge_nexus`**: ten `nexus_*` tools that make the whole committed knowledge base callable from the cortex and swarm. See `docs/training.md` section 9.
  - `nexus_ask`: natural-language question to cited answer with reasoning trace and limitations.
  - `nexus_search`: exhaustive corpus + curriculum search with cross-epoch links.
  - `nexus_cross_epoch`: term genealogy and typed bridges.
  - `nexus_verify_identity`: exact integer identity re-derivation.
  - `nexus_solve_paradigm`: verified demonstrations of invented algebras.
  - `nexus_curriculum`: 110-repository passive curriculum lookup.
  - `nexus_simulate`: invariant-checked, phase-gated simulations.
  - `nexus_phase_status`: live board-exam gate and eval threshold.
  - `nexus_agents`: the eight specialist agents and their allowlists.
  - `nexus_audit`: bounded, read-only defensive audit.
