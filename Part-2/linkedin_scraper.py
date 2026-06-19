"""
LinkedIn Scraper
================
Extracts (company_name, company_website) pairs from a LinkedIn jobs search URL.

Strategy cascade (first available wins):
  1. ScrapeGraphAI cloud   — AI-powered, handles JS + bot detection (SGAI_API_KEY)
  2. LinkedIn guest API    — httpx, no login required, BeautifulSoup parsing
  3. Clearbit autocomplete — free domain enrichment from company name
"""

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("job_source.linkedin")

LINKEDIN_GUEST_API = (
    "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
)
CLEARBIT_API = "https://autocomplete.clearbit.com/v1/companies/suggest"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class CompanyInfo:
    name: str
    website: str | None
    linkedin_url: str | None = None


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def scrape_companies(linkedin_url: str, max_results: int = 5) -> list[CompanyInfo]:
    """
    Given a LinkedIn jobs search URL, return a list of CompanyInfo objects.
    Uses ScrapeGraphAI if SGAI_API_KEY is set, otherwise falls back to the
    LinkedIn guest API + Clearbit domain enrichment.
    """
    logger.info(f"Scraping LinkedIn: {linkedin_url}")

    if os.getenv("SGAI_API_KEY"):
        logger.info("  Using ScrapeGraphAI (SGAI_API_KEY found)")
        companies = await _scrape_via_scrapegraph(linkedin_url, max_results)
        if companies:
            return companies
        logger.warning("  ScrapeGraphAI returned no results — falling back to guest API")

    logger.info("  Using LinkedIn guest API")
    return await _scrape_via_guest_api(linkedin_url, max_results)


# ---------------------------------------------------------------------------
# Strategy 1 — ScrapeGraphAI (primary when SGAI_API_KEY is set)
# ---------------------------------------------------------------------------

async def _scrape_via_scrapegraph(url: str, max_results: int) -> list[CompanyInfo]:
    """
    Use ScrapeGraphAI's SmartScraperGraph to extract company names + websites
    directly from the LinkedIn jobs page. Handles JS rendering and avoids
    LinkedIn's bot detection.
    """
    try:
        from scrapegraphai.graphs import SmartScraperGraph
    except ImportError:
        logger.warning("scrapegraphai not installed — run: pip install scrapegraphai")
        return []

    try:
        prompt = (
            f"Extract up to {max_results} unique companies from this LinkedIn jobs listing page. "
            "For each company return the company name and their official website URL (not a LinkedIn URL). "
            "If the website is unknown, set it to null. "
            "Return a JSON array with keys: company_name, company_website. "
            'Example: [{"company_name": "Stripe", "company_website": "https://stripe.com"}]'
        )

        config = {
            "llm": {"api_key": os.environ.get("OPENAI_API_KEY"), "model": "openai/gpt-4o-mini"},
            "verbose": False,
            "headless": True,
        }

        def _run():
            scraper = SmartScraperGraph(prompt=prompt, source=url, config=config)
            return scraper.run()

        result = await asyncio.to_thread(_run)
        logger.debug(f"  ScrapeGraphAI raw result: {result}")

        # Result can be a list directly or nested under a key
        items = result if isinstance(result, list) else result.get("companies", result.get("data", []))

        companies = []
        seen: set[str] = set()
        async with httpx.AsyncClient(timeout=8) as http:
            for item in (items or [])[:max_results]:
                name = item.get("company_name") or item.get("name", "")
                website = item.get("company_website") or item.get("website")
                if not name or name in seen:
                    continue
                seen.add(name)
                if website and not website.startswith("http"):
                    website = f"https://{website}"
                # If ScrapeGraphAI didn't return a website, try Clearbit
                if not website:
                    website = await _resolve_domain(http, name)
                companies.append(CompanyInfo(name=name, website=website))

        return companies

    except Exception as exc:
        logger.error(f"  ScrapeGraphAI error: {exc}")
        return []


# ---------------------------------------------------------------------------
# Strategy 2 — LinkedIn guest API (no authentication required)
# ---------------------------------------------------------------------------

async def _scrape_via_guest_api(url: str, max_results: int) -> list[CompanyInfo]:
    """
    Fetch job cards from LinkedIn's unauthenticated listing API (paginated),
    then resolve company domains via Clearbit / OpenAI.
    Fetches up to 3 pages so the pipeline has plenty of candidates to work with.
    """
    base_params = _extract_search_params(url)
    companies: list[CompanyInfo] = []
    seen: set[str] = set()
    page_size = 10

    async with httpx.AsyncClient(headers=HEADERS, timeout=20, follow_redirects=True) as client:
        for page_start in range(0, max_results * 6, page_size):
            params = {**base_params, "start": page_start, "count": page_size}
            try:
                resp = await client.get(LINKEDIN_GUEST_API, params=params)
                resp.raise_for_status()
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429:
                    logger.warning("LinkedIn rate-limited (429) — stopping pagination.")
                else:
                    logger.error(f"LinkedIn guest API error: {e}")
                break

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.find_all("div", class_=re.compile(r"base-card"))
            if not cards:
                break  # no more results

            for card in cards:
                name, li_url = _parse_company_from_card(card)
                if not name or name in seen:
                    continue
                seen.add(name)
                await asyncio.sleep(0.3)
                website = await _resolve_domain(client, name)
                companies.append(CompanyInfo(name=name, website=website, linkedin_url=li_url))

            if len(companies) >= max_results * 6:
                break
            await asyncio.sleep(1.0)  # polite pause between pages

    return companies


def _extract_search_params(url: str) -> dict:
    qs = parse_qs(urlparse(url).query)
    return {k: v[0] for k, v in qs.items() if k in ("keywords", "location", "geoId", "f_JT")}


def _parse_company_from_card(card) -> tuple[str | None, str | None]:
    subtitle = card.find("h4", class_=re.compile(r"base-search-card__subtitle"))
    if not subtitle:
        return None, None
    link = subtitle.find("a")
    if not link:
        return subtitle.get_text(strip=True) or None, None
    return link.get_text(strip=True) or None, link.get("href", "").split("?")[0] or None


async def _resolve_domain(client: httpx.AsyncClient, company_name: str) -> str | None:
    """Resolve company name → website. Tries Clearbit first, falls back to OpenAI."""
    # 1 — Clearbit free autocomplete
    try:
        resp = await client.get(CLEARBIT_API, params={"query": company_name}, timeout=8)
        resp.raise_for_status()
        suggestions = resp.json()
        if suggestions:
            domain = suggestions[0].get("domain")
            if domain:
                url = f"https://{domain}"
                # Validate the domain is actually reachable before trusting it
                if await _is_reachable(client, url):
                    return url
                logger.debug(f"  Clearbit domain '{domain}' unreachable for '{company_name}' — trying OpenAI")
    except Exception as exc:
        logger.debug(f"  Clearbit lookup failed for '{company_name}': {exc}")

    # 2 — OpenAI fallback: ask the LLM for the correct website
    if os.getenv("OPENAI_API_KEY"):
        try:
            from openai import AsyncOpenAI
            oai = AsyncOpenAI()
            response = await oai.chat.completions.create(
                model="gpt-4o-mini", max_tokens=60,
                messages=[
                    {"role": "system", "content": "Reply with ONLY the company's official homepage URL (e.g. https://example.com) or 'none' if unknown."},
                    {"role": "user", "content": f"What is the official website of the company '{company_name}'?"},
                ],
            )
            result = response.choices[0].message.content.strip()
            if result and result.lower() != "none" and result.startswith("http"):
                return result.rstrip("/")
        except Exception as exc:
            logger.debug(f"  OpenAI domain lookup failed for '{company_name}': {exc}")

    return None


async def _is_reachable(client: httpx.AsyncClient, url: str) -> bool:
    """Quick HEAD check to see if a URL is reachable."""
    try:
        resp = await client.head(url, timeout=5, follow_redirects=True)
        return resp.status_code < 500
    except Exception:
        return False