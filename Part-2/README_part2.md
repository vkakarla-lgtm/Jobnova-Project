# Jobnova AI Job Source Agent — Part 2

Given a LinkedIn jobs search URL, crawls company names + websites,
navigates to each company's career page, and extracts one open position URL.

## Output format

```
company name, career page URL, open position's URL
```

Example:
```
Stripe, https://stripe.com/jobs, https://stripe.com/jobs/listing/backend-engineer/123456
Anthropic, https://anthropic.com/careers, https://boards.greenhouse.io/anthropic/jobs/789
```

---

## Setup

```bash
python -m venv venv
source venv/bin/activate       # Windows: venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium    # Only needed if SGAI_API_KEY is not set
cp .env.example .env           # Add your SGAI_API_KEY
```

---

## Usage

```bash
python main.py --url "https://www.linkedin.com/jobs/search/?keywords=AI+engineer&location=San+Francisco"

# Limit to 3 companies, save to custom file
python main.py --url "..." --max 3 --output my_results.csv

# Verbose logging to see each strategy firing
python main.py --url "..." --verbose
```

---

## How it works

### Step 1 — LinkedIn scraping

| Method | When used |
|---|---|
| ScrapeGraphAI | Primary — if `SGAI_API_KEY` is set (recommended) |
| LinkedIn guest API + Clearbit | Fallback — no API key needed, may rate-limit |

> Note: Proxycurl shut down in July 2025 after a LinkedIn lawsuit and is no longer available.

### Step 2 — Career page discovery (cascade)

| Strategy | Description |
|---|---|
| A. Common paths | Fast GET checks: `/careers`, `/jobs`, `/join`, etc. |
| B. ScrapeGraphAI | AI extracts career link from any page structure |
| C. Homepage scan | BeautifulSoup keyword match (no API key required) |
| D. Playwright + OpenAI | Browser + LLM fallback (requires `OPENAI_API_KEY`) |

### Step 3 — Job URL extraction

1. ScrapeGraphAI — if `SGAI_API_KEY` set (most reliable for custom career pages)
2. ATS platform patterns — Greenhouse, Lever, Workday, Ashby, etc.
3. Generic path patterns — `/jobs/NNN`, `/careers/slug`
4. OpenAI fallback — reads page links and picks a posting