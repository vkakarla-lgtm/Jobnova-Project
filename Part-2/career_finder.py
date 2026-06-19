"""
Career Page Finder — Web Agent
================================
Given a company website URL, locates:
  1. The careers/jobs page URL
  2. One open position URL from that careers page

Strategy cascade for career page discovery:
  A. Common path probing  — fast httpx HEAD/GET checks (no AI needed)
  B. ScrapeGraphAI        — if SGAI_API_KEY set (handles JS, bot detection)
  C. Homepage link scan   — BeautifulSoup keyword match (no API key required)
  D. Playwright + OpenAI  — browser + LLM fallback (requires OPENAI_API_KEY)

Job URL extraction:
  1. ScrapeGraphAI         — if SGAI_API_KEY set (most reliable)
  2. ATS platform patterns — Greenhouse, Lever, Workday, Ashby, etc.
  3. Generic path patterns — /jobs/NNN, /careers/slug
  4. OpenAI fallback       — reads page links and picks a posting
"""

import asyncio
import logging
import os
import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("job_source.career_finder")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

COMMON_CAREER_PATHS = [
    "/careers", "/jobs", "/work-with-us", "/join-us", "/join",
    "/about/careers", "/company/careers", "/en/careers", "/en/jobs",
    "/opportunities", "/hiring", "/openings", "/open-positions",
    "/career", "/job-openings",
]

CAREER_KEYWORDS = {
    "careers", "career", "jobs", "job", "work with us", "join us",
    "join the team", "we're hiring", "open positions", "open roles",
    "opportunities", "vacancies", "employment",
}

ATS_JOB_PATTERNS = [
    r"boards\.greenhouse\.io/[^/]+/jobs/\d+",
    r"greenhouse\.io/[^/]+/jobs/\d+",
    r"jobs\.lever\.co/[^/]+/[a-f0-9\-]{36}",
    r"myworkdayjobs\.com/.+/job/",
    r"workday\.com/.+/job/",
    r"jobs\.ashbyhq\.com/[^/]+/[a-f0-9\-]{36}",
    r"careers\.smartrecruiters\.com/[^/]+/",
    r"jobs\.jobvite\.com/[^/]+/job/",
    r"[^/]+\.bamboohr\.com/careers/\d+",
    r"ats\.rippling\.com/[^/]+/posting/",
    r"app\.dover\.com/apply/",
]

GENERIC_JOB_PATTERNS = [
    r"/jobs/[a-zA-Z0-9_\-]{6,}",
    r"/careers/[a-zA-Z0-9_\-]{8,}",
    r"/positions/[a-zA-Z0-9_\-]{4,}",
    r"/openings/[a-zA-Z0-9_\-]{4,}",
    r"/job/[a-zA-Z0-9_\-]{6,}",
]

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def find_career_url(company_website: str) -> str | None:
    """
    Locate the careers/jobs page for a given company website.
    Tries strategies in order, returning as soon as one succeeds.
    """
    base = _normalize_url(company_website)
    if not base:
        return None
    logger.info(f"Finding career page for: {base}")

    # A — Probe common paths (fast, no AI)
    career_url = await _probe_common_paths(base)
    if career_url:
        logger.info(f"  [A] Found via common path: {career_url}")
        return career_url

    # B — ScrapeGraphAI (best for JS-heavy or unusual sites)
    if os.getenv("SGAI_API_KEY"):
        career_url = await _scrapegraph_find_career_url(base)
        if career_url:
            logger.info(f"  [B] Found via ScrapeGraphAI: {career_url}")
            return career_url

    # C — BeautifulSoup homepage scan (no API key needed)
    career_url = await _scan_homepage_links(base)
    if career_url:
        logger.info(f"  [C] Found via homepage scan: {career_url}")
        return career_url

    # D — Playwright + OpenAI fallback
    if os.getenv("OPENAI_API_KEY"):
        career_url = await _playwright_llm_navigate(base)
        if career_url:
            logger.info(f"  [D] Found via Playwright+LLM: {career_url}")
            return career_url

    logger.warning(f"  Career page not found for {base}")
    return None


async def find_job_url(career_url: str) -> str | None:
    """
    From a career page, extract one open position URL.
    All candidates are validated reachable before being returned.
    """
    logger.info(f"Finding job URL on: {career_url}")

    # 1 — ScrapeGraphAI (most accurate for any career page structure)
    if os.getenv("SGAI_API_KEY"):
        job_url = await _scrapegraph_find_job_url(career_url)
        if job_url and _is_real_job_url(job_url, career_url) and await _url_is_reachable(job_url):
            logger.info(f"  [SGAI] Job URL found: {job_url}")
            return job_url

    # 2 & 3 — Pattern matching on raw HTML
    html = await _fetch_html(career_url)
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")
    links = [urljoin(career_url, a.get("href", "")) for a in soup.find_all("a", href=True)]

    for link in links:
        if not _is_real_job_url(link, career_url):
            continue
        for pattern in ATS_JOB_PATTERNS:
            if re.search(pattern, link, re.IGNORECASE):
                if await _url_is_reachable(link):
                    logger.info(f"  [ATS] Job URL found: {link}")
                    return link

    base_domain = urlparse(career_url).netloc
    for link in links:
        if not _is_real_job_url(link, career_url):
            continue
        if urlparse(link).netloc != base_domain:
            continue
        for pattern in GENERIC_JOB_PATTERNS:
            if re.search(pattern, link, re.IGNORECASE):
                if await _url_is_reachable(link):
                    logger.info(f"  [GENERIC] Job URL found: {link}")
                    return link

    # 4 — Playwright: render the page in a browser to pick up JS-loaded job links
    if os.getenv("OPENAI_API_KEY"):
        job_url = await _playwright_find_job_url(career_url)
        if job_url and _is_real_job_url(job_url, career_url) and await _url_is_reachable(job_url):
            logger.info(f"  [Playwright] Job URL found: {job_url}")
            return job_url

    logger.warning(f"  No job URL found on {career_url}")
    return None


# ---------------------------------------------------------------------------
# Strategy B — ScrapeGraphAI career page finder
# ---------------------------------------------------------------------------

async def _scrapegraph_find_career_url(company_website: str) -> str | None:
    """
    Ask ScrapeGraphAI to find the careers page URL.
    Handles JavaScript-rendered navigation menus that BeautifulSoup misses.
    """
    try:
        from scrapegraphai.graphs import SmartScraperGraph

        config = {
            "llm": {"api_key": os.environ.get("OPENAI_API_KEY"), "model": "openai/gpt-4o-mini"},
            "verbose": False,
            "headless": True,
        }
        prompt = (
            "Find the URL of the careers, jobs, or open positions page on this website. "
            "Look in the navigation menu, footer, and any 'About' or 'Company' sections. "
            "Return only the full URL as a string, e.g. https://example.com/careers. "
            "If not found, return null."
        )

        def _run():
            scraper = SmartScraperGraph(prompt=prompt, source=company_website, config=config)
            return scraper.run()

        result = await asyncio.to_thread(_run)
        url = _extract_url_from_result(result)
        if url and _is_valid_url(url) and url != company_website:
            return url

    except Exception as exc:
        logger.warning(f"  ScrapeGraphAI career finder error: {exc}")
    return None


async def _scrapegraph_find_job_url(career_url: str) -> str | None:
    """
    Ask ScrapeGraphAI to extract one specific job posting URL from the career page.
    More reliable than regex patterns for custom-built career pages.
    """
    try:
        from scrapegraphai.graphs import SmartScraperGraph

        config = {
            "llm": {"api_key": os.environ.get("OPENAI_API_KEY"), "model": "openai/gpt-4o-mini"},
            "verbose": False,
            "headless": True,
        }
        prompt = (
            "Find one specific job posting URL on this careers page. "
            "It should link to an individual job description, not a category or search page. "
            "Return only the full URL as a string. If none found, return null."
        )

        def _run():
            scraper = SmartScraperGraph(prompt=prompt, source=career_url, config=config)
            return scraper.run()

        result = await asyncio.to_thread(_run)
        url = _extract_url_from_result(result)
        if url and _is_valid_url(url) and url != career_url:
            return url

    except Exception as exc:
        logger.warning(f"  ScrapeGraphAI job URL error: {exc}")
    return None


# ---------------------------------------------------------------------------
# Strategy A — probe common paths
# ---------------------------------------------------------------------------

async def _probe_common_paths(base_url: str) -> str | None:
    async with httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=8, follow_redirects=True) as client:
        for path in COMMON_CAREER_PATHS:
            url = base_url.rstrip("/") + path
            try:
                resp = await client.get(url)
                if resp.status_code == 200 and len(resp.text) > 500:
                    snippet = resp.text[:3000].lower()
                    if any(kw in snippet for kw in ["careers", "jobs", "openings", "positions"]):
                        return str(resp.url)
            except Exception:
                pass
            await asyncio.sleep(0.1)
    return None


# ---------------------------------------------------------------------------
# Strategy C — BeautifulSoup homepage scan
# ---------------------------------------------------------------------------

async def _scan_homepage_links(base_url: str) -> str | None:
    html = await _fetch_html(base_url)
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")
    candidates: list[tuple[int, str]] = []

    for a in soup.find_all("a", href=True):
        href = a.get("href", "").lower()
        text = a.get_text(strip=True).lower()
        full_url = urljoin(base_url, a.get("href", ""))

        if urlparse(full_url).netloc != urlparse(base_url).netloc:
            continue

        score = sum(2 for kw in CAREER_KEYWORDS if kw in text) + \
                sum(1 for kw in CAREER_KEYWORDS if kw in href)

        if score > 0:
            candidates.append((score, full_url))

    if not candidates:
        return None

    candidates.sort(reverse=True)
    best = candidates[0][1]
    return best if best != base_url else None


# ---------------------------------------------------------------------------
# Strategy D — Playwright + OpenAI (original fallback, unchanged)
# ---------------------------------------------------------------------------

async def _playwright_llm_navigate(base_url: str) -> str | None:
    try:
        from openai import AsyncOpenAI
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.set_extra_http_headers(BROWSER_HEADERS)
            await page.goto(base_url, timeout=20_000, wait_until="domcontentloaded")
            await page.wait_for_timeout(1500)

            links_data = await page.evaluate("""() => {
                const anchors = document.querySelectorAll('nav a, header a, footer a, a');
                return Array.from(anchors).slice(0, 60).map(a => ({
                    text: a.innerText.trim().slice(0, 80),
                    href: a.href
                })).filter(l => l.href && l.href.startsWith('http'));
            }""")
            await browser.close()

        if not links_data:
            return None

        link_list = "\n".join(f"  {l['text']!r} → {l['href']}" for l in links_data[:40])
        client = AsyncOpenAI()
        response = await client.chat.completions.create(
            model="gpt-4o", max_tokens=100,
            messages=[
                {"role": "system", "content": "You identify careers page URLs. Reply with ONLY the URL or 'none'."},
                {"role": "user", "content": f"Company: {base_url}\nLinks:\n{link_list}"},
            ],
        )
        result = response.choices[0].message.content.strip()
        if result and result.lower() != "none" and result.startswith("http"):
            return result
    except Exception as exc:
        logger.warning(f"  Playwright+LLM navigation failed: {exc}")
    return None


async def _playwright_find_job_url(career_url: str) -> str | None:
    """
    Launch a real browser, wait for JS to render, then collect all links and
    ask OpenAI to identify a specific job posting URL.
    """
    try:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.set_extra_http_headers(BROWSER_HEADERS)
            await page.goto(career_url, timeout=25_000, wait_until="domcontentloaded")
            await page.wait_for_timeout(2500)  # let JS job listings render

            links_data = await page.evaluate("""() => {
                return Array.from(document.querySelectorAll('a[href]'))
                    .map(a => a.href)
                    .filter(h => h.startsWith('http'));
            }""")
            await browser.close()

        if not links_data:
            return None

        job_url = await _openai_pick_job_url(career_url, list(dict.fromkeys(links_data))[:100])
        return job_url

    except Exception as exc:
        logger.warning(f"  Playwright job URL finder failed: {exc}")
    return None


async def _openai_pick_job_url(career_url: str, links: list[str]) -> str | None:
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI()
        link_list = "\n".join(links[:60])
        response = await client.chat.completions.create(
            model="gpt-4o", max_tokens=100,
            messages=[
                {"role": "system", "content": "You identify job posting URLs. Reply with ONLY the URL or 'none'."},
                {"role": "user", "content": f"Career page: {career_url}\nLinks:\n{link_list}"},
            ],
        )
        result = response.choices[0].message.content.strip()
        if result and result.lower() != "none" and result.startswith("http"):
            return result
    except Exception as exc:
        logger.warning(f"  OpenAI job picker failed: {exc}")
    return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_url_from_result(result) -> str | None:
    """Flexibly extract a URL string from various ScrapeGraphAI result shapes."""
    if result is None:
        return None
    if isinstance(result, str):
        return result.strip() if result.strip().startswith("http") else None
    if isinstance(result, dict):
        for key in ("url", "career_url", "careers_url", "job_url", "link", "href"):
            val = result.get(key)
            if val and isinstance(val, str) and val.startswith("http"):
                return val
        # Sometimes it's nested
        for val in result.values():
            if isinstance(val, str) and val.startswith("http"):
                return val
    return None


async def _url_is_reachable(url: str) -> bool:
    """Quick check that a URL returns a non-error HTTP response."""
    try:
        async with httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=8, follow_redirects=True) as client:
            resp = await client.head(url)
            return resp.status_code < 400
    except Exception:
        return False


def _is_real_job_url(job_url: str, career_url: str) -> bool:
    """A job URL must differ from the career page and not be a mere anchor link."""
    if not job_url or not job_url.startswith("http"):
        return False
    if job_url.rstrip("/") == career_url.rstrip("/"):
        return False
    if _is_anchor_only(job_url, career_url):
        return False
    return True


def _is_anchor_only(link: str, base: str) -> bool:
    """Returns True if link is just the base URL with a fragment — not a real job page."""
    parsed = urlparse(link)
    base_parsed = urlparse(base)
    same_path = parsed.scheme == base_parsed.scheme and parsed.netloc == base_parsed.netloc and parsed.path == base_parsed.path
    return same_path and bool(parsed.fragment)


def _normalize_url(url: str) -> str | None:
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        p = urlparse(url)
        return f"{p.scheme}://{p.netloc}"
    except Exception:
        return None


def _is_valid_url(url: str) -> bool:
    try:
        p = urlparse(url)
        return bool(p.scheme and p.netloc)
    except Exception:
        return False


async def _fetch_html(url: str, timeout: int = 12) -> str | None:
    try:
        async with httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.text
    except Exception as exc:
        logger.debug(f"  HTTP fetch failed for {url}: {exc}")
        return None