"""Tests for the curated AI-jobs board list (api/jobs.py, GET /v1/jobs)."""

from __future__ import annotations

from api.jobs import JOB_BOARDS, visible_job_boards


def test_all_boards_have_name_url_blurb():
    for b in JOB_BOARDS:
        assert b["name"] and b["url"].startswith("https://"), b
        assert b.get("blurb"), b
        assert isinstance(b.get("api"), bool), b


def test_staging_board_hidden_from_public_list():
    names = [b["name"] for b in visible_job_boards()]
    assert "aijobs (koa)" not in names
    assert any(b["name"] == "aijobs (koa)" for b in JOB_BOARDS)  # kept in data


def test_endpoint_serves_only_visible_boards(client):
    r = client.get("/v1/jobs")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list) and len(body) >= 15
    assert all(b["name"] != "aijobs (koa)" for b in body)


def test_ats_note_entry_documents_the_three_public_apis():
    ats = next(b for b in JOB_BOARDS if b["name"].startswith("ATS public job APIs"))
    blurb = ats["blurb"]
    for host in ("boards-api.greenhouse.io", "api.ashbyhq.com", "api.lever.co"):
        assert host in blurb, host
