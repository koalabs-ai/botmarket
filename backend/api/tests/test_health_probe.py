import asyncio

import httpx

from api.scripts import health_probe as hp


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _probe(handler, url="https://a.example"):
    async def go():
        async with _client(handler) as c:
            return await hp.probe_one(c, asyncio.Semaphore(1), "a", url)
    return asyncio.run(go())


def test_health_ok():
    res = _probe(lambda r: httpx.Response(200))
    assert res[:2] == ("a", 1)


def test_no_health_but_agent_card_counts_as_up():
    def h(r):
        return httpx.Response(200 if r.url.path == hp.CARD_PATH else 404)
    assert _probe(h)[1] == 1


def test_no_health_no_card_is_down():
    slug, ok, _ms, err = _probe(lambda r: httpx.Response(404))
    assert ok == 0 and "agent card" in err


def test_network_error_is_down_not_raised():
    def h(r):
        raise httpx.ConnectError("refused")
    assert _probe(h)[1] == 0


def test_deadline_passed_skips_probe():
    async def go():
        async with _client(lambda r: httpx.Response(200)) as c:
            return await hp.probe_one(c, asyncio.Semaphore(1), "a",
                                      "https://a.example", deadline=0.0)
    assert asyncio.run(go()) is None


def test_probe_all_streams_results_and_honours_budget(monkeypatch):
    monkeypatch.setattr(hp, "PublicOnlyTransport",
                        lambda: httpx.MockTransport(lambda r: httpx.Response(200)))
    seen = []
    agents = [(f"s{i}", f"https://s{i}.example") for i in range(5)]
    out = asyncio.run(hp.probe_all(agents, False, seen.append))
    assert len(out) == 5 and seen == out
    seen.clear()
    out = asyncio.run(hp.probe_all(agents, False, seen.append, budget_s=0))
    assert out == [] and seen == []
