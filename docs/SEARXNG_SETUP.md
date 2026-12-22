# Private SearXNG for NEXUS web search

NEXUS's `web_search` tool needs a search backend that does not require a paid
API. This is the self-hosted SearXNG instance that provides it, plus the
wiring that points the tool at it.

The instance lives in [`infra/searxng/`](../infra/searxng) at the repository root. It is
a deployment asset, not a Python package - it runs in its own container.

## Quick start (Windows / PowerShell)

```powershell
cd C:\Users\ashut\nexus\infra\searxng

# Start the instance (detached) and wait until the search endpoint answers
.\start.ps1 -Detach

# Verify the endpoint and the NEXUS tool
python test_searxng.py
```

Point NEXUS at it (`.env` or the shell):

```dotenv
SEARXNG_URL=http://localhost:8080
```

`NEXUS_SEARXNG_URL` is accepted as an alias, as is `SEARXNG_API_KEY` /
`NEXUS_SEARXNG_API_KEY` when the instance is put behind authentication.

On Linux/macOS the same thing is:

```bash
cd infra/searxng
docker compose up -d
export SEARXNG_URL=http://localhost:8080
```

## How NEXUS uses it

The provider chain in
`src/nexus/infrastructure/adapters/execution/extended_tools.py` is:

1. **Operator-private SearXNG instances** - tried first. These are the URLs an
   operator declared that are *not* known public mirrors: the ambient
   `SEARXNG_URL` / `NEXUS_SEARXNG_URL` and the one declared in the project's
   `.env`. A private instance is operator-controlled, has its own IP
   reputation, and is the only provider that reliably answers general queries.
2. **DuckDuckGo HTML** -> **DuckDuckGo Lite** -> **DuckDuckGo instant-answer
   API** - free and unauthenticated. The HTML and Lite endpoints usually serve
   a CAPTCHA when fetched through the IP-pinned SSRF opener, and the
   instant-answer API only knows definitional queries ("python programming")
   and answers HTTP 200 with an empty payload for everything else.
3. **Public SearXNG instances** - last resort. Most of them are rate-limited
   or serve challenges.

The empty instant-answer answer is detected explicitly (`_ddg_api_has_results`)
so that it does not short-circuit the chain and hide the private instance.

### Result quality, filters, and challenge fallback

`web_search` (and the search step inside `web_markdown` / `deep_research`)
accepts optional provider filters in addition to `query` and `max_results`
(clamped to 1-10):

| Parameter | Accepted values | Notes |
| --- | --- | --- |
| `language` | Language code such as `en` or `pt-BR` | Defaults to `en` in the stable query string. |
| `time_range` | `day`, `week`, `month`, `year` (aliases such as `d`/`w` are normalised) | Restricts SearXNG to a recent window. |
| `safe_search` | Boolean, `0`/`1`, `on`/`off`, `moderate`/`strict` | Mapped to SearXNG `safesearch=2` or `0`. |
| `categories` | Comma-separated SearXNG categories, e.g. `general`, `news`, `science` | Defaults to `general` in the stable query string. |

Filters are validated before any network I/O and return a clear error instead
of silently being ignored. They are only appended to the query string when
explicitly supplied, so the default request remains
`...?q=<query>&format=json&language=en&categories=general`. Filters are
forwarded to SearXNG instances only; the DuckDuckGo HTML/Lite/API endpoints
have no equivalent parameters and ignore them.

Parsed results are passed through one deterministic normalizer before they
reach the model:

- Titles and snippets are text-cleaned, and empty entries are dropped.
- URLs are deduplicated using a canonical identity that ignores tracking query
  parameters, fragments, and a `www.` prefix; the original URL is kept for
  display and citation.
- Hits are ranked by a small query-relevance score (title token matches weigh
  more than snippet matches, an exact query phrase in the title gets an
  additional bonus, and `https://` breaks near-ties) while provider order
  breaks remaining ties. `max_results` is applied after ranking.

Challenge pages matter even when the HTTP status is below 400. DuckDuckGo HTML,
Lite, and API responses that look like CAPTCHA/bot challenges (or an empty
instant-answer payload) are treated as a failure of that endpoint only, so the
chain keeps walking to the next endpoint and then to public SearXNG mirrors.
The same per-candidate rule applies to SearXNG: a 429, CAPTCHA page, or JSON
body with no usable results moves on instead of ending the search.

### The environment precedence trap

`di/container.py` loads `.env` with `load_dotenv(..., override=False)` **on
purpose** - a deployment must be able to win over the file. The side effect is
that a stale `SEARXNG_URL` left behind in a long-lived shell silently
out-ranks the project's `.env`.

That is how search dies: the stale value points at a public mirror, the mirror
answers HTTP 429, and search returns nothing while the private instance sits
right there answering perfectly well.

Two things guard against it:

- **The chain reads both sources.** `searxng_instances.resolve_instances()`
  collects the ambient value *and* the `.env` value, ranks the operator's
  private instances first (ambient before file, so a deployment still wins),
  and keeps the public mirrors as the last resort. A stale ambient URL can no
  longer take search down - at worst it costs one fallback attempt.
- **Every candidate gets a turn.** A private instance that answers HTTP 429,
  serves a CAPTCHA page, or returns an empty result set is a failure of *that*
  instance only; the chain moves on to the next candidate instead of ending.

To see what the running process would use:

```powershell
python -c "from nexus.infrastructure.adapters.execution.searxng_instances import resolve_instances; [print(i.kind, i.url) for i in resolve_instances()]"
```

If the private instance is not listed first, a stale ambient value is winning.
Fix it in the shell that launched the server:

```powershell
$env:SEARXNG_URL = "http://localhost:8080"
```

or permanently for the account:

```powershell
[Environment]::SetEnvironmentVariable("SEARXNG_URL", "http://localhost:8080", "User")
```

Remember that a shell keeps the value it inherited at start-up, so a terminal
opened *before* the change still carries the old URL. Open a new one, or set
the variable explicitly in the shell that starts the server.

### SSRF handling

A private instance is allowed to be local. `safe_http_fetch_detailed` is
called with `allow_local=True` for the operator-configured URL only; public
fallback instances keep the normal SSRF checks. A request to
`http://localhost:8080` is therefore reachable, while `http://169.254.169.254`
is not.

The SearXNG json format has to be enabled explicitly - see below.

## Configuration notes

`infra/searxng/config/settings.yml` is validated against the schema of the image in
use. The settings that matter:

| Setting | Why |
| --- | --- |
| `search.formats: [html, json]` | The json format is **off by default** so public instances cannot be scraped. Without it `/search?format=json` answers HTTP 403 while the html search page still works - which looks exactly like a bot block. |
| `server.limiter: false` | The private instance is not public, and the bot limiter only gets in the way. |
| `engines[].disabled` / `inactive` | `use_default_settings: true` merges the engine list **by name**, so an engine that the shipped defaults disable stays disabled unless the flags are set explicitly. Bing, Google and Qwant are disabled by default; Startpage and Mojeek are inactive. |
| `general.contact_url` | Some engines refuse to register without it. |
| `brand.*` | Url strings in this version - booleans are rejected by the schema. |

Health check: the image ships python but no `curl`, so the compose health
probe is a python one-liner. A `curl`-based probe marks the container
unhealthy forever.

## Troubleshooting

**HTTP 403 on `?format=json`** - `search.formats` does not include `json`.
See the table above.

**`Invalid settings.yml`** - the file does not match the schema of the image
version. The exact complaint is in the container log:

```powershell
docker compose logs searxng
```

**No results** - check which engines are active:

```powershell
docker exec nexus-searxng /usr/local/searxng/.venv/bin/python -c "from searx import settings; print([(e['name'], e.get('disabled'), e.get('inactive')) for e in settings['engines'] if e['name'] in ('bing','brave','google cse','qwant','startpage','mojeek','duckduckgo')])"
```

**Docker daemon not running** - `start.ps1` fails loudly in that case instead
of claiming the instance started.

**`SearXNG rate-limited or overloaded (HTTP 429)` and no results** - the
server is talking to a public mirror instead of the private instance. Look at
the `endpoint` in the error payload: if it is not `http://localhost:8080`, a
stale ambient `SEARXNG_URL` is winning. See
[the environment precedence trap](#the-environment-precedence-trap).

**Search works in one shell and not in another** - same cause. The shell that
started the server inherited a different `SEARXNG_URL` than the one you are
testing in.

## Security notes

1. `server.secret_key` in `settings.yml` is a placeholder - change it before
   exposing the instance beyond localhost.
2. Put the instance behind a reverse proxy with TLS for anything but local
   use.
3. The instance binds to `0.0.0.0` inside the container but only publishes
   port 8080 on the host; keep the published port bound to localhost if the
   host is not trusted.
4. No paid API keys are needed. Bing/Brave/Google keys are optional and only
   improve result quality.

## Files

| Path | Purpose |
| --- | --- |
| `infra/searxng/docker-compose.yml` | The container definition. |
| `infra/searxng/config/settings.yml` | The instance configuration. |
| `searxng/start.ps1` | Start/stop/restart helper with real exit-code checks. |
| `searxng/test_searxng.py` | Integration check against the running instance. |
| `searxng/README.md` | Short operator quick reference. |
| `src/nexus/infrastructure/adapters/execution/searxng_instances.py` | Resolves and ranks the SearXNG candidates (private first, public last). |
| `src/nexus/infrastructure/adapters/execution/extended_tools.py` | `web_search` filter validation, provider chain, challenge fallback, canonical dedupe, and relevance ranking. |
