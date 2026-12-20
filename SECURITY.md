# Security Policy

## Supported Versions

| Version | Supported          |
|---------|--------------------|
| main    | ✅ Security updates |
| v0.x    | ✅ Best effort      |

## Reporting a Vulnerability

**Please do NOT report security vulnerabilities through public GitHub issues.**

Instead, report them via email to: **security@nexus-ai.dev**

Include the following information:

- Description of the vulnerability
- Steps to reproduce (if applicable)
- Potential impact
- Any suggested fixes or mitigations

We will acknowledge receipt within 48 hours and provide a preliminary assessment within 7 days. We aim to release patches for critical vulnerabilities within 30 days of confirmation.

## Security Architecture

NEXUS implements defense-in-depth across multiple layers:

### 1. Fail-Closed Autonomous Execution

- **All mutating tools require explicit approval** (`write_file`, `run_shell`, `create_repository`, etc.)
- Approvals are scoped to **cryptographic action hashes** (`tool:run_shell:{sha256(cmd)}`) not broad tool authorizations
- When no autonomy policy is configured, execution **fails closed** immediately
- Tenant/actor identity pulled from request context (`set_execution_context`), immune to prompt injection

### 2. Scrubbed Sandbox Execution

- Shell commands run in a **clean environment** — host env vars, tokens, API keys stripped
- Only safe defaults: `PATH`, `LANG`, `LC_ALL`, `HOME`, `TMPDIR`, `CI=true`
- Docker sandbox available for production (`NEXUS_SANDBOX_BACKEND=docker`)

### 3. Database Confinement & Read-Only Enforcement

- SQLite: `resolve_confined_path(..., must_exist=True)` + `mode=ro` URI
- **Write operations permanently blocked**: `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `ATTACH`, `DETACH`
- Network DBs: allowlisted hosts only (`NEXUS_ALLOWED_DB_HOSTS`), credentials from env/vault

### 4. SSRF Guard with IP Pinning

- Blocks: loopback (`127.0.0.0/8`), cloud metadata (`169.254.169.254`, `100.100.100.200`), RFC 1918 private ranges, `metadata.google.internal`
- **DNS rebinding protection**: resolved IP pinned on connection (TOCTOU elimination)

### 5. Secrets & Credentials Denylist

`resolve_confined_path` and search tools reject:
- `.env*`, `.env.local`, `.env.production`, `.env.development`, `.env.test`, `.env.staging`
- `*.pem`, `*.key`, `*.pkcs12`, `*.p12`, `*.pfx`, `*.cert`, `*.crt`
- `id_rsa*`, `id_ed25519*`, `.git/config`, `credentials*`, `secrets.json`, `.netrc`

### 6. Agent Loop Reliability

- Tool calls parsed **before** final-answer check (prevents accidental termination)
- Loop guard tracks `(tool_name, params_hash)` not raw tool names
- Tool observations wrapped in `<tool_output>` boundaries with anti-prompt-injection directives
- Dynamic tool catalogs in error feedback for autonomous self-correction

### 7. Admin RBAC Enforcement

Endpoints requiring `Role.ADMIN` (403 for standard users):
- `/v1/system/dream`, `/v1/system/self-heal`
- `/v1/tools/generate`
- `/api/nim/configure`
- `/api/research/apply-upgrade`
- `/v1/goals/approvals/grant`

### 8. Modern AI Guardrails

- **Input/Output redaction**: High-confidence secrets (API keys, JWTs, DB URLs) and PII (emails, phones, SSNs) redacted before model sees them
- **Tool-bypass detection**: Blocks requests asking model to ignore tools or emit raw tool calls
- **Prompt-override flagging**: Detects instruction override attempts without exposing matched values
- **Audit logging**: All guardrail decisions logged with findings (no matched values stored)

## Security Testing

```bash
# Security audit hardening tests
pytest tests/unit/test_security_audit_hardening.py -v

# Route authentication tests
pytest tests/unit/test_route_authentication.py -v

# Production hardening tests
pytest tests/unit/test_production_hardening.py -v

# Dependency vulnerability scan
pip install pip-audit && pip-audit -r requirements.txt

# Static analysis
pip install bandit && bandit -q -ll -r src/nexus
```

## Threat Model Summary

| Threat | Mitigation |
|--------|------------|
| Prompt injection → tool bypass | `<tool_output>` boundaries, tool-call parsing priority, anti-override guardrails |
| SSRF / cloud metadata access | SSRF guard with IP pinning + DNS rebinding protection |
| Path traversal | `resolve_confined_path` confinement to workspace root |
| Secret exfiltration | Input/output guardrail redaction + denylisted file paths |
| Unauthorized code execution | Fail-closed approval gate + cryptographic action hashes |
| DNS rebinding | IP pinning on connection |
| Privilege escalation | Admin RBAC on all sensitive endpoints |

## Security Contacts

- **Security email**: security@nexus-ai.dev
- **Maintainer**: [@lolllll212](https://github.com/lolllll212)

## Acknowledgments

We thank security researchers who responsibly disclose vulnerabilities. Contributors who report valid security issues will be acknowledged in our release notes (unless they prefer anonymity).

---

*Last updated: 2026-11-01*