# Submission pre-screen (2-dec-2026)

Public submissions (`POST /v1/submit`, form at /submit) land in `submissions` as
`pending_review`. `backend/api/scripts/qualify_submissions.py` applies the rule
below; the human review page (tailnet only, `/review/submissions`) handles the rest.

## The rule

Dry-run by default: it prints counts and writes nothing. With `--apply` it only
touches rows still `pending_review`, and every change stores `review_reason` and
`reviewed_at`. Nothing is ever deleted and nothing is ever approved by the script.

| Case | New status | review_reason |
|---|---|---|
| Same normalised URL as an earlier submission | duplicate | same URL as #id |
| First submission of a URL already in the catalog (agents, mcp_servers, x402_services) | duplicate | already in the catalog |
| First submission of a URL already approved | duplicate | same URL already approved |
| Sender filed 10+ unrelated sites, or 20+ URLs in one day (bulk / link spam) | spam | sender filed N ... |
| `--check-links` only: host does not resolve, or 404/410 on two checks 5 s apart | rejected | dead link |
| Everything else | stays pending_review | - |

Dead-link details: only the first row of each URL is checked. A bare host
answering 404 at `/` is a normal API base and counts as alive; 404/410 counts only
when the URL has a path. Timeouts, 5xx, TLS errors and non-public hosts are
"unknown" and stay pending. Requests go through the SSRF guard (`api/netguard.py`).

## Who approves

Approve stays human, or an agent that can cite a verifiable source (the agent's own
manifest, repo, or a working x402 probe). Use the review page; give a reason, it is
stored in `review_reason` and shown in the list.

## Running it

    python -m api.scripts.qualify_submissions --db data/botmarket.db --check-links          # dry-run
    python -m api.scripts.qualify_submissions --db data/botmarket.db --check-links --apply  # write

Back up the sqlite file before `--apply`. To undo a row: set its status back to
`pending_review` and clear `review_reason`.
