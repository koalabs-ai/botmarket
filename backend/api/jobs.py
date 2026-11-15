"""Curated job boards and feeds for AI engineers — the data behind /v1/jobs.

Unlike the catalog tables, this list is static and hand-curated: these are
pointers to where AI jobs are published, not listings themselves. `api` marks
whether the board exposes a machine-readable feed (RSS/JSON) that a future
ingest could pull. `live: False` hides an entry from the API and the UI
(staging boards stay dark until their final domain exists).

URLs verified HTTP 200 on 2026-11-10.
"""

from __future__ import annotations

from typing import Any

JOB_BOARDS: list[dict[str, Any]] = [
    {"name": "aijobs.net", "url": "https://aijobs.net",
     "blurb": "AI-only job board; RSS feed at /feed/.", "api": True},
    {"name": "ai-jobs.net", "url": "https://ai-jobs.net",
     "blurb": "AI/ML job board with salary data; RSS at /rss/.", "api": True},
    {"name": "Remotive", "url": "https://remotive.com",
     "blurb": "Remote jobs board with software-dev and AI categories.", "api": False},
    {"name": "RemoteOK", "url": "https://remoteok.com",
     "blurb": "Remote jobs with a strong AI/ML section; public JSON API at /api.", "api": True},
    {"name": "Wellfound (ex-AngelList Talent)", "url": "https://wellfound.com/role/r/artificial-intelligence",
     "blurb": "Startup jobs; AI role hub.", "api": False},
    {"name": "Y Combinator Jobs", "url": "https://www.ycombinator.com/jobs",
     "blurb": "Jobs at YC startups.", "api": False},
    {"name": "Built In (AI)", "url": "https://builtin.com/artificial-intelligence",
     "blurb": "US tech-hub AI jobs.", "api": False},
    {"name": "Hugging Face Jobs", "url": "https://huggingface.co/jobs",
     "blurb": "Hugging Face's own openings (AI/ML).", "api": False},
    {"name": "Prompt Jobs", "url": "https://promptjobs.dev",
     "blurb": "Prompt engineering jobs.", "api": False},
    {"name": "JobList.ai", "url": "https://joblist.ai",
     "blurb": "AI job aggregator.", "api": False},
    {"name": "web3.career (AI jobs)", "url": "https://web3.career/ai-jobs",
     "blurb": "AI jobs in web3.", "api": False},
    {"name": "Cryptocurrency Jobs (AI)", "url": "https://cryptocurrencyjobs.co/ai",
     "blurb": "AI jobs in crypto.", "api": False},
    {"name": "Kaggle Careers", "url": "https://www.kaggle.com/careers",
     "blurb": "Kaggle (Google) openings.", "api": False},
    {"name": "Airtable Jobs", "url": "https://airtable.com/jobs",
     "blurb": "Airtable openings.", "api": False},
    {"name": "Toptal (apply)", "url": "https://www.toptal.com/talent/apply",
     "blurb": "Freelance AI talent network.", "api": False},
    # ATS public job APIs — no keys needed; each serves a company's open roles
    # as JSON once you know its board token/org slug:
    #   Greenhouse: boards-api.greenhouse.io/v1/boards/<token>/jobs
    #   Ashby:      api.ashbyhq.com/posting-api/organization/<org>/published-job-posts
    #   Lever:      api.lever.co/v0/postings/<co>
    {"name": "ATS public job APIs (Greenhouse / Ashby / Lever)",
     "url": "https://boards-api.greenhouse.io/v1/boards/<token>/jobs",
     "blurb": "Public JSON job feeds per company, no keys: Greenhouse boards-api "
              "(boards-api.greenhouse.io/v1/boards/<token>/jobs), Ashby posting-api "
              "(api.ashbyhq.com/posting-api/organization/<org>/published-job-posts), "
              "Lever (api.lever.co/v0/postings/<co>).",
     "api": True},
    # Staging: hidden from the API and UI until the final domain exists.
    {"name": "aijobs (koa)", "url": "https://aijobs.koa.dev",
     "blurb": "KOA's own AI jobs board (staging).", "api": True, "live": False},
]


def visible_job_boards() -> list[dict[str, Any]]:
    """Entries fit for public display (drops live=False staging boards)."""
    return [b for b in JOB_BOARDS if b.get("live", True)]
