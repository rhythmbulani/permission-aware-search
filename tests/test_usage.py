from fastapi.testclient import TestClient

from permission_aware_search.app import create_app
from permission_aware_search.limits import DailyLimit
from permission_aware_search.store import Store
from permission_aware_search.usage import Usage


def amounts(reply):
    return {a.label: a.used for service in reply.services for a in service.amounts}


def test_copies_add_up_and_a_new_month_starts_at_zero(redis):
    now, cpu = [1_798_000_000.0], [0.0]  # December 2026
    copies = [
        Usage(DailyLimit(300), 300, Store(redis, "t"), True, lambda: now[0], lambda: cpu[0])
        for _ in range(2)
    ]
    cpu[0] = 360.0  # each copy used 0.1 processor hours, starting up included
    for copy in copies:
        for _ in range(3):
            copy.record(600)
        copy.save()
    seen = amounts(copies[0].read())
    assert seen["Requests"] == 6
    assert seen["Processor time"] == 0.2
    assert seen["Memory time"] == 2.0  # one hour of requests at 2 GB
    assert seen["Commands"] > 0
    now[0] += 31 * 86_400
    assert amounts(copies[1].read())["Requests"] == 0


def test_counts_are_kept_while_the_store_is_down(redis):
    now = [1_798_000_000.0]
    store = Store(redis, "wrong")
    usage = Usage(DailyLimit(300), 300, store, True, lambda: now[0], lambda: 0.0)
    now[0] += 60
    usage.record(1)  # tries to save, and must not break the request
    store._token = "t"
    assert amounts(usage.read())["Requests"] == 1


def test_only_services_in_use_are_listed():
    reply = Usage(DailyLimit(300), 300).read()
    assert [service.name for service in reply.services] == ["Google Gemini"]


def test_usage_is_public_but_shows_only_numbers(rules, searcher, redis, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    app = create_app(rules, searcher, "signing-secret", store=Store(redis, "t"))
    with TestClient(app) as client:
        reply = client.get("/usage")
    assert reply.status_code == 200
    services = reply.json()["services"]
    assert [s["name"] for s in services] == ["Google Gemini", "Vercel hosting", "Upstash Redis"]
    for service in services:
        assert set(service) == {"name", "period", "note", "amounts"}
        for amount in service["amounts"]:
            assert set(amount) == {"label", "used", "limit", "unit"}
    assert "127.0.0.1" not in reply.text and "secret" not in reply.text


def test_store_failure_gives_away_nothing(rules, searcher, redis):
    client = TestClient(create_app(rules, searcher, "s", store=Store(redis, "wrong-token")))
    reply = client.get("/usage")
    assert reply.status_code == 503
    assert reply.json() == {"detail": "Usage can't be read right now."}
    assert client.get("/roles").status_code == 200
