"""GET /v1/skills ?pricing= filter and GET /v1/skill/{slug} detail.

The seed skill has no slug, so the tests add their own rows: one without
pricing_model (counts as free) and one marked paid.
"""
import sqlite3

import pytest

import api.db


@pytest.fixture()
def client(client):
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        cols = {r[1] for r in db.execute("PRAGMA table_info(skills)")}
        listed = ", listed" if "listed" in cols else ""
        lv = ", 1" if "listed" in cols else ""
        db.execute(f"INSERT INTO skills(name, slug, description, url, source{listed}) VALUES "
                   f"('Plain','plain-skill','d','https://github.com/o/r/tree/main/skills/plain','git'{lv})")
        db.execute(f"INSERT INTO skills(name, slug, description, url, source, pricing_model{listed}) VALUES "
                   f"('Pro','pro-skill','d','https://github.com/o/r/tree/main/skills/pro','git','paid'{lv})")
        db.commit()
    finally:
        db.close()
    return client


def test_skills_pricing_free_includes_unpriced_skill(client):
    r = client.get("/v1/skills", params={"pricing": "free"})
    assert r.status_code == 200
    assert {s["slug"] for s in r.json()} == {None, "plain-skill"}
    assert all(s["pricing_model"] == "free" for s in r.json())


def test_skills_pricing_paid(client):
    r = client.get("/v1/skills", params={"pricing": "paid"})
    assert r.status_code == 200
    assert [s["slug"] for s in r.json()] == ["pro-skill"]


def test_skills_pricing_no_match(client):
    assert client.get("/v1/skills", params={"pricing": "freemium"}).json() == []


def test_skills_without_pricing_returns_all_with_field(client):
    r = client.get("/v1/skills")
    assert r.status_code == 200
    assert r.json() and all("pricing_model" in s for s in r.json())


def test_skill_detail_by_slug(client):
    r = client.get("/v1/skill/plain-skill")
    assert r.status_code == 200
    body = r.json()
    assert body["slug"] == "plain-skill" and "install" in body


def test_skill_detail_unknown_slug_404(client):
    assert client.get("/v1/skill/nope-nope").status_code == 404
