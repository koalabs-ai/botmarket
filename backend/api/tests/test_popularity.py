"""T2.1 — popularity score monotonicity + per-category percentile bounds."""

from datetime import datetime, timezone

from api.main import category_percentile, popularity_ranked, popularity_score


NOW = datetime(2026, 10, 9, tzinfo=timezone.utc)


def test_score_is_monotonic_in_stars_and_downloads():
    """More stars or more downloads never lowers the score."""
    base = popularity_score(10.0, 100.0, "2026-01-01T00:00:00Z", now=NOW)
    assert popularity_score(11.0, 100.0, "2026-01-01T00:00:00Z", now=NOW) > base
    assert popularity_score(10.0, 200.0, "2026-01-01T00:00:00Z", now=NOW) > base
    assert popularity_score(15.0, 100.0, "2026-01-01T00:00:00Z", now=NOW) > base
    assert popularity_score(10.0, 500.0, "2026-01-01T00:00:00Z", now=NOW) > base


def test_score_ignores_none_and_negative():
    """None or negative inputs are treated as zero."""
    assert popularity_score(None, None, None, now=NOW) == 0.0
    assert popularity_score(-5.0, None, None, now=NOW) == 0.0
    assert popularity_score(None, -10.0, None, now=NOW) == 0.0


def test_recency_contribution_is_nonnegative():
    """Recency from pushed_at never lowers the score vs a newer push."""
    old = popularity_score(0.0, 0.0, "2020-01-01T00:00:00Z", now=NOW)
    new = popularity_score(0.0, 0.0, "2026-10-08T00:00:00Z", now=NOW)
    assert new > old


def test_recency_bounded_0_to_30():
    """Recency contribution is bounded between 0 and 30."""
    recent = popularity_score(0.0, 0.0, "2026-10-09T00:00:00Z", now=NOW)
    old = popularity_score(0.0, 0.0, "2010-01-01T00:00:00Z", now=NOW)
    assert 0.0 <= old <= 30.0
    assert 0.0 < recent <= 30.0
    assert recent >= old


def test_percentile_empty():
    assert category_percentile([], 5.0) == 0.0


def test_percentile_single_item():
    assert category_percentile([10.0], 10.0) == 0.0


def test_percentile_is_between_0_and_100():
    scores = [10.0, 20.0, 30.0, 40.0, 50.0]
    for s in scores:
        p = category_percentile(scores, s)
        assert 0.0 <= p <= 100.0, f"percentile {p} out of [0,100] for score {s}"


def test_percentile_order_respects_score_order():
    scores = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert category_percentile(scores, 10.0) == 0.0
    assert category_percentile(scores, 30.0) == 40.0
    assert category_percentile(scores, 50.0) == 80.0


def test_popularity_ranked_adds_fields():
    rows = [
        {"name": "a", "category": "dev", "stars": 10, "downloads_weekly": 100, "pushed_at": "2026-01-01T00:00:00Z"},
        {"name": "b", "category": "dev", "stars": 5,  "downloads_weekly": 50,  "pushed_at": "2026-01-01T00:00:00Z"},
        {"name": "c", "category": "db",  "stars": 20,  "downloads_weekly": 200, "pushed_at": "2026-01-01T00:00:00Z"},
    ]
    ranked = popularity_ranked(rows)
    assert all("popularity" in r for r in ranked)
    assert all("popularity_percentile" in r for r in ranked)


def test_popularity_ranked_sort_descending():
    rows = [
        {"name": "low",  "category": "x", "stars": 1.0, "downloads_weekly": 0.0, "pushed_at": None},
        {"name": "high", "category": "x", "stars": 100.0, "downloads_weekly": 0.0, "pushed_at": None},
    ]
    ranked = popularity_ranked(rows)
    assert ranked[0]["name"] == "high"
    assert ranked[1]["name"] == "low"


def test_popularity_ranked_separate_category_percentiles():
    rows = [
        {"name": "top-dev",     "category": "dev", "stars": 100.0, "downloads_weekly": 0.0, "pushed_at": None},
        {"name": "bottom-dev",  "category": "dev", "stars": 1.0,   "downloads_weekly": 0.0, "pushed_at": None},
        {"name": "top-db",      "category": "db",  "stars": 50.0,  "downloads_weekly": 0.0, "pushed_at": None},
        {"name": "bottom-db",   "category": "db",  "stars": 1.0,  "downloads_weekly": 0.0, "pushed_at": None},
    ]
    ranked = popularity_ranked(rows)
    dev_items   = {r["name"]: r["popularity_percentile"] for r in ranked if r["category"] == "dev"}
    db_items    = {r["name"]: r["popularity_percentile"] for r in ranked if r["category"] == "db"}
    # Within each category, top-dev > bottom-dev and top-db > bottom-db
    assert dev_items["top-dev"] > dev_items["bottom-dev"]
    assert db_items["top-db"] > db_items["bottom-db"]
    # Percentiles are within [0, 100]
    for pct in list(dev_items.values()) + list(db_items.values()):
        assert 0.0 <= pct <= 100.0
    # Dev and db percentiles are computed independently
    assert dev_items["top-dev"] >= 0.0
    assert db_items["top-db"] >= 0.0
    assert dev_items["top-dev"] + dev_items["bottom-dev"] <= 100.0
    assert db_items["top-db"] + db_items["bottom-db"] <= 100.0
    # Cross-category: top in any category can have any percentile independently
    assert 0.0 <= dev_items["top-dev"] <= 100.0
    assert 0.0 <= db_items["top-db"] <= 100.0
    assert 0.0 <= dev_items["bottom-dev"] <= 100.0
    assert 0.0 <= db_items["bottom-db"] <= 100.0
