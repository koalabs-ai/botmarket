"""api.scripts.ingest — catalog ingestion package.

All future scrapers live here. Shared primitives:

- ``dedupe.canonical_key(url, github_url)`` — stable identity key for a
  catalog row, used to detect the same entity across sources.
- ``dedupe.merge_duplicates(conn, table, dry_run=True)`` — collapse rows that
  share a canonical_key, unioning provenance into ``sources``.

Scraper contract (F1+): every scraper MUST set ``source`` (its own label),
``source_url`` (where the row came from), and ``canonical_key`` (via
``canonical_key``), and SHOULD append its label to ``sources`` instead of
overwriting ``source`` when the row already exists.
"""
