# NEXUS Private SearXNG

A private SearXNG instance for NEXUS search tools. Avoids the CAPTCHAs and
rate limits that plague public instances, and needs no paid API.

Full guide: [`docs/SEARXNG_SETUP.md`](../docs/SEARXNG_SETUP.md).

## Quick Start

```powershell
# 1. Start SearXNG (detached, waits until the endpoint answers)
.\start.ps1 -Detach

# 2. Verify it's working
python test_searxng.py

# 3. Configure NEXUS environment
$env:SEARXNG_URL = "http://localhost:8080"
# Optional: $env:SEARXNG_API_KEY = "your-api-key"
```

## Commands

```powershell
# Start in foreground (see logs)
.\start.ps1

# Start in background
.\start.ps1 -Detach

# Start with logs following
.\start.ps1 -Detach -Logs

# Stop
.\start.ps1 -Stop

# Restart
.\start.ps1 -Restart

# Rebuild image (after config changes)
.\start.ps1 -Build -Detach

# View logs
docker compose logs -f searxng
```

Every docker invocation is exit-code checked: a failed `docker compose up`
exits non-zero instead of reporting a successful start.

## Test It

```powershell
# Run the NEXUS integration test (endpoint + web_search tool)
python test_searxng.py

# Manual API test (note: curl is an alias for Invoke-WebRequest in
# PowerShell - use curl.exe for the real binary)
curl.exe "http://localhost:8080/search?q=python+programming&format=json"
```

## Configure NEXUS

Add to your `.env` file or shell profile:

```dotenv
# Required - base URL of the instance (no /search suffix)
SEARXNG_URL=http://localhost:8080

# Optional (if you enable auth in settings.yml)
SEARXNG_API_KEY=your-api-key
```

`NEXUS_SEARXNG_URL` / `NEXUS_SEARXNG_API_KEY` work as aliases.

## Configuration

Edit `config/settings.yml` to:

- Add API keys for Bing, Brave, Google (better results, still optional)
- Change `secret_key` for production
- Enable Redis for rate limiting
- Customize engines/categories

Two settings are load-bearing and easy to get wrong:

- `search.formats` must contain `json`. The json format is off by default and
  `/search?format=json` answers HTTP 403 without it - even though the html
  search page works, so it looks like a bot block.
- `use_default_settings: true` merges the engine list by name, so an engine
  the shipped defaults disable stays disabled unless you set `disabled: false`
  and `inactive: false` yourself.

## Health Check

```powershell
# Check container status (should say "healthy")
docker compose ps

# Check the search endpoint
curl.exe "http://localhost:8080/search?q=test&format=json"

# View resource usage
docker stats nexus-searxng
```

## Troubleshooting

**Container won't start:**

```powershell
docker compose logs searxng
```

**HTTP 403 on `?format=json`:** add `json` to `search.formats` in
`config/settings.yml` and restart.

**`Invalid settings.yml`:** the file does not match the schema of the image
version. The exact complaint is in the container log.

**Port 8080 in use:**
Change `ports` in `docker-compose.yml` to `"8081:8080"`.

**No results:**
- Check engine configuration in `settings.yml`
- Verify internet connectivity from container
- Some engines may require API keys

**Rate limited:**
- Enable Redis in `docker-compose.yml`
- Set `redis.enabled: true` in `settings.yml`

## Architecture

```
┌─────────────────┐     ┌──────────────────┐
│   NEXUS Agent   │────▶│  Private SearXNG │
│  (web_search)   │     │  (your instance) │
└─────────────────┘     └────────┬─────────┘
                                  │
                     ┌────────────┼────────────┐
                     ▼            ▼            ▼
                DuckDuckGo      Bing        Google CSE
                (no auth)     (no key req.)  (no key req.)
```

Your private instance maintains its own IP reputation, avoiding CAPTCHAs that plague public instances.
