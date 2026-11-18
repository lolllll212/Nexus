# Private SearXNG for NEXUS web search

NEXUS's `web_search` tool needs a search backend that does not require a paid
API. This is the self-hosted SearXNG instance that provides it, plus the
wiring that points the tool at it.

The instance lives in [`searxng/`](../searxng) at the repository root. It is
a deployment asset, not a Python package - it runs in its own container.

## Quick start (Windows / PowerShell)

```powershell
cd C:\Users\ashut\nexus\searxng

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
cd searxng
docker compose up -d
export SEARXNG_URL=http://localhost:8080
```

## How NEXUS uses it

The provider chain in
`src/nexus/infrastructure/adapters/execution/extended_tools.py` is:

1. **Configured SearXNG** (`SEARXNG_URL`) - tried first when set. A private
   instance is operator-controlled, has its own IP reputation, and is the only
   provider that reliably answers general queries.
2. **DuckDuckGo HTML** -> **DuckDuckGo Lite** -> **DuckDuckGo instant-answer
   API** - free and unauthenticated. The HTML and Lite endpoints usually serve
   a CAPTCHA when fetched through the IP-pinned SSRF opener, and the
   instant-answer API only knows definitional queries ("python programming")
   and answers HTTP 200 with an empty payload for everything else.
3. **Public SearXNG instances** - last resort when no private instance is
   configured. Most of them are rate-limited or serve challenges.

The empty instant-answer answer is detected explicitly (`_ddg_api_has_results`)
so that it does not short-circuit the chain and hide the private instance.

### SSRF handling

A configured instance is allowed to be local. `safe_http_fetch_detailed` is
called with `allow_local=True` for the operator-configured URL only; public
fallback instances keep the normal SSRF checks. A request to
`http://localhost:8080` is therefore reachable, while `http://169.254.169.254`
is not.

The SearXNG json format has to be enabled explicitly - see below.

## Configuration notes

`searxng/config/settings.yml` is validated against the schema of the image in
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
| `searxng/docker-compose.yml` | The container definition. |
| `searxng/config/settings.yml` | The instance configuration. |
| `searxng/start.ps1` | Start/stop/restart helper with real exit-code checks. |
| `searxng/test_searxng.py` | Integration check against the running instance. |
| `searxng/README.md` | Short operator quick reference. |
