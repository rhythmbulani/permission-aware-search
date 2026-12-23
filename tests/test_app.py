import pytest
from fastapi.testclient import TestClient
from itsdangerous import URLSafeTimedSerializer

from permission_aware_search import app as app_module
from permission_aware_search.app import create_app


@pytest.fixture(scope="module")
def client(rules, searcher):
    return TestClient(create_app(rules, searcher, "test-secret"))


def headers(client, role):
    token = client.post("/session", json={"role": role}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_roles_get_different_results(client):
    body = {"question": "salary bands hiring"}
    hr = client.post("/search", json=body, headers=headers(client, "hr-manager")).json()
    intern = client.post("/search", json=body, headers=headers(client, "intern")).json()
    assert "hiring" in hr["results"][0]["url"]
    assert len(intern["results"]) == 5
    assert not any("hiring" in result["url"] for result in intern["results"])
    assert all(result["title"] and result["excerpt"] for result in intern["results"])


def test_role_sent_in_the_request_is_ignored(client):
    session = headers(client, "intern")
    plain = client.post("/search", json={"question": "salary bands"}, headers=session)
    sneaky = client.post(
        "/search?role=hr-manager",
        json={"question": "salary bands", "role": "hr-manager", "groups": ["people"]},
        headers=session | {"X-Role": "hr-manager"},
    )
    assert sneaky.status_code == 200
    assert sneaky.json() == plain.json()


def test_missing_edited_or_forged_session_is_rejected(client):
    token = headers(client, "intern")["Authorization"].removeprefix("Bearer ")
    signature = token.partition(".")[2]
    forged = URLSafeTimedSerializer("wrong-secret", salt="session").dumps({"role": "hr-manager"})
    other = URLSafeTimedSerializer("test-secret", salt="session").dumps({"role": "hr-manager"})
    edited = f"{other.partition('.')[0]}.{signature}"
    for bad in (None, "", "nonsense", forged, edited):
        sent = {} if bad is None else {"Authorization": f"Bearer {bad}"}
        assert client.post("/search", json={"question": "x"}, headers=sent).status_code == 401


def test_expired_session_is_rejected(client, monkeypatch):
    session = headers(client, "intern")
    monkeypatch.setattr(app_module, "SESSION_SECONDS", -1)
    assert client.post("/search", json={"question": "x"}, headers=session).status_code == 401


def test_unknown_role_cannot_start_a_session(client):
    assert client.post("/session", json={"role": "ceo"}).status_code == 422


@pytest.mark.parametrize("question", ["", "   ", "x" * 501, None])
def test_bad_question_gets_a_clear_error(client, question):
    reply = client.post("/search", json={"question": question}, headers=headers(client, "intern"))
    assert reply.status_code == 422
