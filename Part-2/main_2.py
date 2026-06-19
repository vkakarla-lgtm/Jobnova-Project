"""
Jobnova AI Job Source Agent — Part 2
=======================================
CLI tool that:
  1. Accepts a LinkedIn jobs search URL
  2. Extracts company names + websites (LinkedIn guest API + Clearbit)
  3. For each company, navigates to their career page (web agent)
  4. Extracts one open position URL
  5. Outputs results as CSV

Usage:
    python main.py --url "https://www.linkedin.com/jobs/search/?keywords=AI+engineer&location=San+Francisco"

    # Limit to 3 companies
    python main.py --url "..." --max 3

    # Specify output file
    python main.py --url "..." --output results.csv

    # Verbose logging
    python main.py --url "..." --verbose
"""

import argparse
import asyncio
import csv
import logging
import sys
from dataclasses import dataclass

from dotenv import load_dotenv

from career_finder import find_career_url, find_job_url
from linkedin_scraper import CompanyInfo, scrape_companies

load_dotenv()


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass
class JobSourceResult:
    company_name: str
    career_page_url: str | None
    open_position_url: str | None

    def to_row(self) -> list[str]:
        return [
            self.company_name,
            self.career_page_url or "NOT_FOUND",
            self.open_position_url or "NOT_FOUND",
        ]


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

async def run_pipeline(
    linkedin_url: str,
    max_companies: int = 5,
) -> list[JobSourceResult]:
    """
    Full end-to-end pipeline: LinkedIn URL → CSV-ready results.
    Only outputs complete rows (career page + job URL both found).
    Keeps processing candidates until max_companies complete results are collected.
    """

    # Step 1 — scrape LinkedIn for a large pool of candidates
    print(f"\n[1/3] Scraping LinkedIn for companies…")
    companies: list[CompanyInfo] = await scrape_companies(linkedin_url, max_results=max_companies)

    if not companies:
        print("  No companies found. Check your LinkedIn URL and try again.")
        return []

    print(f"  Found {len(companies)} candidates: {[c.name for c in companies]}")

    complete: list[JobSourceResult] = []
    tried = 0

    for company in companies:
        if len(complete) >= max_companies:
            break

        tried += 1
        print(f"\n  [{len(complete)}/{max_companies} complete] Trying: {company.name}")

        if not company.website:
            print(f"  No website resolved — skipping")
            continue

        print(f"  Website: {company.website}")

        # Step 2 — find career page
        career_url = await find_career_url(company.website)
        if not career_url:
            print(f"  Career page not found — skipping")
            continue

        print(f"  Career page: {career_url}")

        # Step 3 — find one job posting
        job_url = await find_job_url(career_url)
        if not job_url:
            print(f"  No job URL found — skipping")
            continue

        print(f"  Job URL: {job_url} ✓")
        complete.append(JobSourceResult(
            company_name=company.name,
            career_page_url=career_url,
            open_position_url=job_url,
        ))

        await asyncio.sleep(1.0)

    print(f"\n  Done — {len(complete)} complete results from {tried} candidates tried.")
    return complete


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def write_csv(results: list[JobSourceResult], output_path: str) -> None:
    """Write results to a CSV file in the required format."""
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["company_name", "career_page_url", "open_position_url"])
        for r in results:
            writer.writerow(r.to_row())
    print(f"\nResults written to: {output_path}")


def print_results(results: list[JobSourceResult]) -> None:
    """Pretty-print results to stdout."""
    print("\n" + "=" * 70)
    print("RESULTS")
    print("=" * 70)
    for r in results:
        print(f"\nCompany:      {r.company_name}")
        print(f"Career page:  {r.career_page_url or 'NOT_FOUND'}")
        print(f"Job posting:  {r.open_position_url or 'NOT_FOUND'}")
    print("=" * 70)

    # Also print in the exact CSV format requested
    print("\nCSV format:")
    print("company name, career page URL, open position's URL")
    for r in results:
        print(
            f"{r.company_name}, "
            f"{r.career_page_url or 'NOT_FOUND'}, "
            f"{r.open_position_url or 'NOT_FOUND'}"
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Jobnova AI Job Source Agent — Part 2",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--url",
        required=True,
        help="LinkedIn jobs search URL to scrape",
    )
    parser.add_argument(
        "--max",
        type=int,
        default=5,
        dest="max_companies",
        help="Maximum number of companies to process (default: 5)",
    )
    parser.add_argument(
        "--output",
        default="results.csv",
        help="Path for the output CSV file (default: results.csv)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Always show our top-level logs regardless of verbose flag
    logging.getLogger("job_source").setLevel(
        logging.DEBUG if args.verbose else logging.INFO
    )

    print(f"Jobnova AI Job Source Agent")
    print(f"LinkedIn URL: {args.url}")
    print(f"Max companies: {args.max_companies}")

    results = await run_pipeline(args.url, max_companies=args.max_companies)

    if results:
        print_results(results)
        write_csv(results, args.output)
    else:
        print("No results to write.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
