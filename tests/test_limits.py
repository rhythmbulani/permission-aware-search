import pytest
from fastapi.testclient import TestClient

from permission_aware_search import app as app_module
from permission_aware_search.app import create_app
from permission_aware_search.limits import DailyLimit, VisitorLimit


class CountingLLM:
    calls = 0

    def generate(self, instructions, prompt):
        self.calls += 1
        return '{"found": true, "answer": "Yes [1]."}'


def test_visitor_limit_is_per_visitor_and_recovers():
    now = [0.0]
    limit = VisitorLimit(2, clock=lambda: now[0])
    assert [limit.allow("a") for _ in range(3)] == [True, True, False]
    assert limit.allow("b")
    now[0] = 60.0
    assert limit.allow("a")


def test_daily_limit_resets_the_next_day():
    now = [0.0]
    limit = DailyLimit(1, clock=lambda: now[0])
    assert [limit.allow(), limit.allow()] == [True, False]
    now[0] = 86_400.0
    assert limit.allow()


def ask(client, token):
    return client.post(
        "/ask", json={"question": "salary bands"}, headers={"Authorization": f"Bearer {token}"}
    )


def test_too_many_requests_get_429_before_any_llm_call(rules, searcher):
    llm = CountingLLM()
    client = TestClient(create_app(rules, searcher, "s", llm, visitors=VisitorLimit(3)))
    token = client.post("/session", json={"role": "intern"}).json()["token"]
    assert [ask(client, token).status_code for _ in range(4)] == [200, 200, 429, 429]
    assert llm.calls == 2


def test_after_the_daily_limit_only_pages_are_shown(rules, searcher):
    llm = CountingLLM()
    client = TestClient(create_app(rules, searcher, "s", llm, answers=DailyLimit(1)))
    token = client.post("/session", json={"role": "intern"}).json()["token"]
    assert ask(client, token).json()["found"]
    second = ask(client, token).json()
    assert second["answer"] == app_module.DAILY_LIMIT_REACHED
    assert len(second["sources"]) == 5
    assert llm.calls == 1


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/static/style.css"])
def test_page_files_are_served(rules, searcher, path):
    reply = TestClient(create_app(rules, searcher, "s")).get(path)
    assert reply.status_code == 200
    if path == "/":
        assert "Simulated access rules" in reply.text
        assert "script-src 'self'" in reply.headers["content-security-policy"]


def test_roles_lists_what_each_role_can_see(rules, searcher):
    roles = TestClient(create_app(rules, searcher, "s")).get("/roles").json()
    assert {role["id"] for role in roles} == set(rules.roles)
