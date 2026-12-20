# ── Security tool implementations ──────────────────────────────────────

def _categorize_severity(score: int) -> str:
    """Categorize a quality score into a severity level."""
    if score >= 8:
        return "critical"
    elif score >= 6:
        return "high"
    elif score >= 4:
        return "medium"
    elif score >= 2:
        return "low"
    return "info"

def _parse_ports(port_str: str) -> list[int]:
    """Parse a port specification like '80,443,8000-8010' into a list of ports."""
    ports: list[int] = []
    for part in port_str.split(","):
        part = part.strip()
        if "-" in part:
            start, end = part.split("-", 1)
            ports.extend(range(int(start.strip()), int(end.strip()) + 1))
        else:
            ports.append(int(part))
    return ports[:100]  # cap to 100 ports to avoid abuse

async def _fetch_url(url: str, timeout: float = 10.0) -> dict[str, Any]:
    """Fetch a URL and return status, headers, and body."""
    import aiohttp
    try:
        connector = aiohttp.TCPConnector(ssl=False)
        async with aiohttp.ClientSession(connector=connector) as session:
            async with session.get(url, timeout=timeout) as resp:
                text = await resp.text()
                return {
                    "status": resp.status,
                    "headers": dict(resp.headers),
                    "url": str(resp.url),
                    "body": text,
                }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

async def _web_security_scan(params: dict[str, Any]) -> dict[str, Any]:
    """Run a comprehensive security scan against a target URL.

    Checks HTTP security headers, SSL/TLS certificate, common open ports,
    and looks for basic vulnerabilities.
    """
    target = str(params.get("url", "")).strip()
    if not target:
        return {"ok": False, "error": "url is required"}

    if not target.startswith(("http://", "https://")):
        target = "https://" + target

    findings: list[dict[str, Any]] = []

    # 1. Fetch the page and check headers
    fetch_result = await _fetch_url(target)
    if not fetch_result.get("ok"):
        return {
            "ok": False,
            "error": f"Could not fetch {target}: {fetch_result.get('error', 'unknown error')}",
        }

    headers = fetch_result.get("headers", {})
    status = fetch_result.get("status", 0)

    # Security headers check
    security_headers = {
        "content-security-policy": "Content Security Policy",
        "x-frame-options": "X-Frame-Options",
        "x-content-type-options": "X-Content-Type-Options",
        "strict-transport-security": "Strict-Transport-Security",
        "referrer-policy": "Referrer-Policy",
        "permissions-policy": "Permissions-Policy",
        "x-xss-protection": "X-XSS-Protection",
    }

    header_findings: list[dict[str, Any]] = []
    for header, label in security_headers.items():
        present = header.lower() in {k.lower() for k in headers.keys()}
        header_findings.append(
            {
                "header": header,
                "label": label,
                "present": present,
                "value": headers.get(header, headers.get(header.title(), "")),
                "risk": "low" if present else "medium",
            }
        )

    missing_headers = [h for h in header_findings if not h["present"]]
    header_score = len([h for h in header_findings if h["present"]]) / max(
        len(header_findings), 1
    )

    # 2. SSL certificate check
    ssl_info: dict[str, Any] = {"enabled": target.startswith("https://")}
    if target.startswith("https://"):
        parsed = urlparse(target)
        host = parsed.hostname or ""
        port = parsed.port or 443
        ssl_info = await _check_ssl_cert(host, port)

    # 3. Port scan common ports
    common_ports = [21, 22, 23, 25, 53, 80, 110, 111, 135, 139, 143, 443, 445, 993, 995, 1723, 3306, 3389, 5432, 5900, 6379, 8080, 8443, 8888, 27017]
    open_ports: list[dict[str, Any]] = []
    for port in common_ports:
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(parsed.hostname or "localhost", port),
                timeout=1.0,
            )
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            open_ports.append({"port": port, "status": "open"})
        except Exception:
            pass

        # Calculate overall score
        total_checks = len(header_findings) + len(open_ports) + (1 if ssl_info.get("enabled") else 0)
        passed_checks = len([h for h in header_findings if h["present"]]) + (
            1 if ssl_info.get("valid") else 0
        )
        score = int((passed_checks / max(total_checks, 1)) * 100) if total_checks > 0 else 0

        return {
            "ok": True,
            "target": target,
            "status": status,
            "score": score,
            "summary": f"Security scan complete: {passed_checks}/{total_checks} checks passed",
            "headers": header_findings,
            "ssl": ssl_info,
            "open_ports": open_ports,
            "recommendations": [
                "Enable Content Security Policy to prevent XSS attacks",
                "Enable Strict-Transport-Security to enforce HTTPS",
                "Enable X-Frame-Options to prevent clickjacking",
                "Close unnecessary open ports",
            ],
            "security": {
                "scan_type": "web_security",
                "target": target,
                "checks_performed": total_checks,
                "checks_passed": passed_checks,
            },
        }

async def _web_security_headers(params: dict[str, Any]) -> dict[str, Any]:
    """Check security headers on a target URL."""
    target = str(params.get("url", "")).strip()
    if not target:
        return {"ok": False, "error": "url is required"}

    if not target.startswith(("http://", "https://")):
        target = "https://" + target

    fetch_result = await _fetch_url(target)
    if not fetch_result.get("ok"):
        return {
            "ok": False,
            "error": f"Could not fetch {target}: {fetch_result.get('error', 'unknown error')}",
        }

    headers = fetch_result.get("headers", {})

    security_headers = {
        "content-security-policy": "Content Security Policy",
        "x-frame-options": "X-Frame-Options",
        "x-content-type-options": "X-Content-Type-Options",
        "strict-transport-security": "Strict-Transport-Security",
        "referrer-policy": "Referrer-Policy",
        "permissions-policy": "Permissions-Policy",
        "x-xss-protection": "X-XSS-Protection",
        "access-control-allow-origin": "Access-Control-Allow-Origin",
        "server": "Server",
        "x-powered-by": "X-Powered-By",
    }

    headers_found: list[dict[str, Any]] = []
    for header, label in security_headers.items():
        present = header.lower() in {k.lower() for k in headers.keys()}
        headers_found.append(
            {
                "header": header,
                "label": label,
                "present": present,
                "value": headers.get(header, headers.get(header.title(), "")),
            }
        )

    present_count = sum(1 for h in headers_found if h["present"])
    score = int((present_count / len(security_headers)) * 100)

    return {
        "ok": True,
        "target": target,
        "status": fetch_result.get("status", 0),
        "score": score,
        "headers": headers_found,
        "summary": f"{present_count}/{len(security_headers)} security headers present",
    }

async def _ssl_cert_check(params: dict[str, Any]) -> dict[str, Any]:
    """Check SSL/TLS certificate for a target."""
    target = str(params.get("url", "")).strip()
    if not target:
        return {"ok": False, "error": "url is required"}

    if not target.startswith("https://"):
        target = "https://" + target

    parsed = urlparse(target)
    host = parsed.hostname or ""
    port = parsed.port or 443

    result = await _check_ssl_cert(host, port)
    return result

async def _port_scan(params: dict[str, Any]) -> dict[str, Any]:
    """Scan common ports on a target host."""
    target = str(params.get("target", "")).strip()
    if not target:
        return {"ok": False, "error": "target is required"}

    ports_str = str(params.get("ports", "21,22,23,25,53,80,110,443,445,3306,3389,5432,8080,8443,8000"))
    ports = _parse_ports(ports_str)

    open_ports: list[dict[str, Any]] = []
    closed_ports: list[int] = []

    for port in ports:
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(target, port), timeout=1.0
            )
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            open_ports.append({"port": port, "status": "open"})
        except Exception:
            closed_ports.append(port)

    return {
        "ok": True,
        "target": target,
        "ports_scanned": len(ports),
        "open_ports": open_ports,
        "closed_ports": closed_ports,
        "summary": f"Scanned {len(ports)} ports, {len(open_ports)} open",
    }

async def _website_clone(params: dict[str, Any]) -> dict[str, Any]:
    """Clone a website for offline analysis.

    Downloads the page HTML and associated assets (CSS, JS, images)
    to a temporary directory for offline analysis.
    """
    target = str(params.get("url", "")).strip()
    if not target:
        return {"ok": False, "error": "url is required"}

    if not target.startswith(("http://", "https://")):
        target = "https://" + target

    import aiohttp

    try:
        connector = aiohttp.TCPConnector(ssl=False)
        async with aiohttp.ClientSession(connector=connector) as session:
            async with session.get(target, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                html = await resp.text()
                base_url = str(resp.url)
    except Exception as exc:
        return {"ok": False, "error": f"Failed to fetch {target}: {exc}"}

    import re
    from urllib.parse import urljoin

    # Extract asset URLs
    asset_patterns = [
        r'<link[^>]+href=["\']([^"\']+)["\']',
        r'<script[^>]+src=["\']([^"\']+)["\']',
        r'<img[^>]+src=["\']([^"\']+)["\']',
        r'<link[^>]+href=["\']([^"\']+)["\']',
    ]

    assets: list[str] = []
    for pattern in asset_patterns:
        for match in re.finditer(pattern, html, re.IGNORECASE):
            url = match.group(1)
            absolute_url = urljoin(target, url)
            if absolute_url.startswith(("http://", "https://")):
                assets.append(absolute_url)

    # Deduplicate
    assets = list(dict.fromkeys(assets))

    # Download assets
    downloaded: list[dict[str, Any]] = []
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=False)) as session:
        for asset_url in assets[:20]:  # Limit to 20 assets
            try:
                async with session.get(asset_url, timeout=aiohttp.ClientTimeout(total=10)) as r:
                    content = await r.read()
                    downloaded.append(
                        {
                            "url": asset_url,
                            "status": r.status,
                            "size": len(content),
                            "content_type": r.headers.get("content-type", ""),
                        }
                    )
                except Exception:
                    downloaded.append({"url": asset_url, "status": 0, "error": "failed"})

        return {
            "ok": True,
            "target": target,
            "html_size": len(html),
            "assets_found": len(assets),
            "assets_downloaded": len([a for a in downloaded if a.get("status", 0) == 200]),
            "assets": downloaded[:10],
            "summary": f"Cloned {target}: {len(assets)} assets found, {len([a for a in downloaded if a.get("status", 0) == 200])} downloaded",
        }

async def _website_analyzer(params: dict[str, Any]) -> dict[str, Any]:
    """Analyze a website's structure, technologies, and security posture."""
    target = str(params.get("url", "")).strip()
    if not target:
        return {"ok": False, "error": "url is required"}

    if not target.startswith(("http://", "https://")):
        target = "https://" + target

    fetch_result = await _fetch_url(target)
    if not fetch_result.get("ok"):
        return {
            "ok": False,
            "error": f"Could not fetch {target}: {fetch_result.get('error', 'unknown error')}",
        }

    headers = fetch_result.get("headers", {})
    html = fetch_result.get("body", "")

    # Detect technologies
    technologies: list[str] = []
    server = headers.get("server", "")
    if server:
        technologies.append(f"Server: {server}")

    powered_by = headers.get("x-powered-by", "")
    if powered_by:
        technologies.append(f"Powered-By: {powered_by}")

    # Detect CMS/framework patterns
    if "wp-content" in html or "wordpress" in html.lower():
        technologies.append("CMS: WordPress")
    if "drupal" in html.lower():
        technologies.append("CMS: Drupal")
    if "joomla" in html.lower():
        technologies.append("CMS: Joomla")
    if "react" in html.lower() or "__next" in html.lower():
        technologies.append("Framework: React/Next.js")
    if "vue" in html.lower():
        technologies.append("Framework: Vue.js")
    if "angular" in html.lower():
        technologies.append("Framework: Angular")
    if "bootstrap" in html.lower():
        technologies.append("Framework: Bootstrap")
    if "jquery" in html.lower():
        technologies.append("Library: jQuery")

    # Count links, forms, images
    links = len(re.findall(r'<a[^>]+href=', html, re.IGNORECASE))
    forms = len(re.findall(r'<form[^>]+', html, re.IGNORECASE))
    images = len(re.findall(r'<img[^>]+', html, re.IGNORECASE))
    scripts = len(re.findall(r'<script[^>]+', html, re.IGNORECASE))
    stylesheets = len(re.findall(r'<link[^>]+rel=["\']stylesheet["\']', html, re.IGNORECASE))

    # Check for forms without CSRF protection
    csrf_protected = "csrf" in html.lower() or "csrfmiddlewaretoken" in html.lower()
    forms_without_csrf = forms - (1 if csrf_protected else 0)

    return {
        "ok": True,
        "target": target,
        "status": fetch_result.get("status", 0),
        "technologies": technologies,
        "stats": {
            "links": links,
            "forms": forms,
            "images": images,
            "scripts": scripts,
            "stylesheets": stylesheets,
        },
        "security": {
            "has_csrf_protection": csrf_protected,
            "forms_without_csrf": forms_without_csrf,
            "has_https": target.startswith("https://"),
            "security_headers_present": sum(
                1
                for h in [
                    "content-security-policy",
                    "x-frame-options",
                    "x-content-type-options",
                    "strict-transport-security",
                ]
                if h.lower() in {k.lower() for k in headers.keys()}
            ),
        },
        "summary": f"Analyzed {target}: {len(technologies)} technologies detected, {forms} forms, {links} links",
    }
