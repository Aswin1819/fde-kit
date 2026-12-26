"""Connector framework tests: retries, rate limits, pagination, idempotency, auth, fixtures.

All offline: httpx.MockTransport plays the API; sleeps are captured, not slept.
"""

import json
import time

import httpx
import pytest

from hf_model_scout.connectors import (
    AuthError,
    BearerTokenEnv,
    ConfigError,
    ConnectorError,
    CursorPagination,
    FixtureMissingError,
    LinkHeaderPagination,
    NotFoundError,
    OffsetPagination,
    PageNumberPagination,
    RateLimitedError,
    RestConnector,
    RetryPolicy,
    ServerError,
    TransportError,
    UnexpectedResponseError,
)
from hf_model_scout.connectors.base import derive_idempotency_key
from hf_model_scout.connectors.ratelimit import Throttle, parse_rate_limit
from hf_model_scout.observability import SPAN_SINK


class Demo(RestConnector):
    name = "demo"
    base_url = "https://api.test"
    retry = RetryPolicy(max_attempts=4, base_delay=0.1, max_delay=5, jitter=False)


def make(handler, **kw):
    sleeps: list[float] = []
    conn = Demo(transport=httpx.MockTransport(handler), fixture_mode="off", sleep=sleeps.append, **kw)
    return conn, sleeps


def test_retries_5xx_with_exponential_backoff_then_succeeds():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={"ok": True})

    conn, sleeps = make(handler)
    assert conn.get_json("/x") == {"ok": True}
    assert len(calls) == 3
    assert sleeps == [0.1, 0.2]


def test_gives_up_after_max_attempts_with_typed_error():
    conn, sleeps = make(lambda req: httpx.Response(500, text="boom"))
    with pytest.raises(ServerError) as exc:
        conn.get_json("/x")
    assert exc.value.status == 500
    assert len(sleeps) == 3


def test_429_honours_retry_after_header():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, json=[])

    conn, sleeps = make(handler)
    conn.get_json("/x")
    assert sleeps == [2.0]


def test_429_persisting_raises_rate_limited():
    conn, _ = make(lambda req: httpx.Response(429, headers={"Retry-After": "1"}))
    with pytest.raises(RateLimitedError):
        conn.get_json("/x")


def test_4xx_is_not_retried():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(404, text="nope")

    conn, sleeps = make(handler)
    with pytest.raises(NotFoundError):
        conn.get_json("/missing")
    assert calls == [1] and sleeps == []


def test_401_maps_to_auth_error():
    conn, _ = make(lambda req: httpx.Response(401))
    with pytest.raises(AuthError):
        conn.get_json("/x")


def test_403_with_exhausted_rate_limit_waits_like_a_429():
    # GitHub answers an exhausted window with 403 + x-ratelimit-remaining: 0; it used to raise AuthError.
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 2)}
            return httpx.Response(403, json={"message": "API rate limit exceeded"}, headers=headers)
        return httpx.Response(200, json=[])

    conn, sleeps = make(handler)
    assert conn.get_json("/x") == []
    assert len(calls) == 2 and 0 < sleeps[0] <= 3


def test_403_rate_limit_that_persists_is_a_rate_limit_error_not_auth():
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 1)}
    conn, _ = make(lambda req: httpx.Response(403, headers=headers))
    with pytest.raises(RateLimitedError):
        conn.get_json("/x")
    conn, _ = make(lambda req: httpx.Response(403, headers={"x-ratelimit-remaining": "40"}))
    with pytest.raises(AuthError):  # a real permission problem stays an AuthError
        conn.get_json("/x")


def test_html_login_page_is_a_typed_error_with_a_hint():
    page = "<html><body>Sign in to Contoso SSO</body></html>"
    conn, _ = make(lambda req: httpx.Response(200, text=page, headers={"content-type": "text/html"}))
    with pytest.raises(UnexpectedResponseError, match="not JSON \\(text/html\\).*base_url") as exc:
        conn.get_json("/x")
    assert isinstance(exc.value, ConnectorError) and exc.value.status == 200
    with pytest.raises(UnexpectedResponseError):
        list(conn.paginate("/x"))


def test_transport_errors_are_retried_then_wrapped():
    def handler(req):
        raise httpx.ConnectError("dns failure", request=req)

    conn, sleeps = make(handler)
    with pytest.raises(TransportError):
        conn.get_json("/x")
    assert len(sleeps) == 3


def test_idempotency_key_is_stable_across_retries():
    keys = []

    def handler(req):
        keys.append(req.headers.get("Idempotency-Key"))
        return httpx.Response(502) if len(keys) == 1 else httpx.Response(201, json={"id": 1})

    conn, _ = make(handler)
    conn.post_json("/notes", {"text": "hi"})
    assert keys[0] and keys[0] == keys[1]


def test_identical_writes_get_different_keys_unless_derived():
    keys = []

    def handler(req):
        keys.append(req.headers.get("Idempotency-Key"))
        return httpx.Response(201, json={})

    conn, _ = make(handler)
    conn.post_json("/notes", {"text": "hi"})
    conn.post_json("/notes", {"text": "hi"})
    assert keys[0] != keys[1]  # two deliberate notes are two writes
    derived = derive_idempotency_key("POST", "/notes", {"text": "hi"})
    conn.post_json("/notes", {"text": "hi"}, idempotency_key=derived)
    assert keys[2] == derived == derive_idempotency_key("POST", "/notes", {"text": "hi"})


def test_unkeyed_post_is_not_retried_on_5xx_or_timeout():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(502)

    conn, _ = make(handler)
    conn.idempotency_header = None
    with pytest.raises(ServerError):
        conn.post_json("/notes", {"text": "hi"})
    assert len(calls) == 1

    def timeout(req):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=req)

    conn2, _ = make(timeout)
    conn2.idempotency_header = None
    calls.clear()
    with pytest.raises(TransportError):
        conn2.post_json("/notes", {"text": "hi"})
    assert len(calls) == 1


def test_retry_after_longer_than_max_delay_raises_instead_of_hammering():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, headers={"Retry-After": "120"})

    conn, sleeps = make(handler)
    with pytest.raises(RateLimitedError, match="120s"):
        conn.get_json("/x")
    assert len(calls) == 1 and sleeps == []


def test_retry_policy_rejects_zero_attempts():
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=0)


def test_explicit_idempotency_key_wins():
    seen = {}

    def handler(req):
        seen["key"] = req.headers["Idempotency-Key"]
        return httpx.Response(200, json={})

    conn, _ = make(handler)
    conn.post_json("/notes", {"a": 1}, idempotency_key="my-key")
    assert seen["key"] == "my-key"


def test_bearer_auth_from_env(monkeypatch):
    monkeypatch.setenv("DEMO_TOKEN", "abc123")
    seen = {}

    def handler(req):
        seen["auth"] = req.headers.get("Authorization")
        return httpx.Response(200, json={})

    conn, _ = make(handler, auth=BearerTokenEnv("DEMO_TOKEN"))
    conn.get_json("/x")
    assert seen["auth"] == "Bearer abc123"


def test_missing_env_var_fails_fast_with_its_name(monkeypatch):
    monkeypatch.delenv("DEMO_TOKEN", raising=False)
    conn, _ = make(lambda req: httpx.Response(200), auth=BearerTokenEnv("DEMO_TOKEN"))
    with pytest.raises(ConfigError, match="DEMO_TOKEN"):
        conn.check_config()


def test_cursor_pagination_walks_all_pages():
    pages = {None: {"data": [1, 2], "next_cursor": "b"}, "b": {"data": [3], "next_cursor": None}}

    def handler(req):
        return httpx.Response(200, json=pages[req.url.params.get("cursor")])

    conn, _ = make(handler)
    assert list(conn.paginate("/items", paginator=CursorPagination())) == [1, 2, 3]


def test_link_header_pagination_and_max_items():
    def handler(req):
        page = int(req.url.params.get("page", "1"))
        headers = {"Link": f'<https://api.test/items?page={page + 1}>; rel="next"'} if page < 3 else {}
        return httpx.Response(200, json=[page * 10, page * 10 + 1], headers=headers)

    conn, _ = make(handler)
    assert list(conn.paginate("/items", paginator=LinkHeaderPagination())) == [10, 11, 20, 21, 30, 31]
    assert list(conn.paginate("/items", paginator=LinkHeaderPagination(), max_items=3)) == [10, 11, 20]


def test_page_number_and_offset_walk_to_the_empty_page():
    data = list(range(5))

    def handler(req):
        p = req.url.params
        if "page" in p:
            size, page = int(p["per_page"]), int(p["page"])
            return httpx.Response(200, json=data[(page - 1) * size : page * size])
        off, lim = int(p["offset"]), int(p["limit"])
        return httpx.Response(200, json=data[off : off + lim])

    conn, _ = make(handler)
    assert list(conn.paginate("/a", paginator=PageNumberPagination(page_size=2))) == data
    assert list(conn.paginate("/a", paginator=OffsetPagination(limit=2))) == data
    assert list(conn.paginate("/a", paginator=PageNumberPagination(page_size=2, stop_on_short_page=True))) == data


def test_server_capped_page_size_does_not_truncate():
    data = list(range(230))

    def handler(req):
        p = req.url.params
        if "page" in p:
            size, page = min(int(p["per_page"]), 50), int(p["page"])
            return httpx.Response(200, json=data[(page - 1) * size : page * size])
        off, lim = int(p["offset"]), min(int(p["limit"]), 50)
        return httpx.Response(200, json=data[off : off + lim])

    conn, _ = make(handler)
    assert list(conn.paginate("/a", paginator=PageNumberPagination(page_size=100))) == data
    assert list(conn.paginate("/a", paginator=OffsetPagination(limit=100))) == data


def test_repeated_cursor_raises_instead_of_looping():
    conn, _ = make(lambda req: httpx.Response(200, json={"data": [1], "next_cursor": "same"}))
    with pytest.raises(ConnectorError, match="loop"):
        list(conn.paginate("/items", paginator=CursorPagination()))


def test_next_link_to_another_host_is_refused():
    def handler(req):
        return httpx.Response(200, json=[1], headers={"Link": '<https://evil.test/steal>; rel="next"'})

    conn, _ = make(handler)
    with pytest.raises(ConnectorError, match="another host"):
        list(conn.paginate("/items", paginator=LinkHeaderPagination()))


def test_rate_limit_header_formats():
    assert parse_rate_limit({"Retry-After": "7"}).retry_after == 7
    gh = parse_rate_limit({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1100"}, now=1_000)
    assert gh.remaining == 0 and gh.reset_after == 1100  # small value treated as a delta
    epoch = parse_rate_limit({"X-RateLimit-Remaining": "3", "X-RateLimit-Reset": "1700000060"}, now=1_700_000_000)
    assert epoch.reset_after == 60
    ietf = parse_rate_limit({"RateLimit": '"api";r=497;t=47', "RateLimit-Policy": '"fixed window";"api";q=500;w=300'})
    assert (ietf.remaining, ietf.reset_after, ietf.limit) == (497, 47.0, 500)


def test_exhausted_window_pauses_before_next_call():
    def handler(req):
        return httpx.Response(200, json={}, headers={"RateLimit": '"api";r=0;t=3'})

    clock = [100.0]
    sleeps: list[float] = []

    def fake_sleep(s):
        sleeps.append(s)
        clock[0] += s

    conn = Demo(transport=httpx.MockTransport(handler), fixture_mode="off", sleep=fake_sleep, clock=lambda: clock[0])
    conn.get_json("/x")
    conn.get_json("/x")
    assert sleeps == [3.0]


def test_throttle_spaces_requests():
    clock = [0.0]
    sleeps = []

    def fake_sleep(s):
        sleeps.append(round(s, 3))
        clock[0] += s

    t = Throttle(rps=4, clock=lambda: clock[0], sleep=fake_sleep)
    t.wait()
    t.wait()
    t.wait()
    assert sleeps == [0.25, 0.25]


def test_every_attempt_emits_a_span():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else httpx.Response(200, json={})

    conn, _ = make(handler)
    conn.get_json("/x?token=secret")
    spans = SPAN_SINK.named("connector.request")
    assert [s.attributes["attempt"] for s in spans] == [1, 2]
    assert all("secret" not in json.dumps(s.attributes) for s in spans)


def test_record_then_replay_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_TOKEN", "super-secret-token")

    def live(req):
        return httpx.Response(200, json={"items": [1, 2]}, headers={"Set-Cookie": "s=1", "X-Request-Id": "abc"})

    rec = Demo(
        transport=httpx.MockTransport(live),
        fixture_mode="record",
        fixtures_dir=tmp_path,
        auth=BearerTokenEnv("DEMO_TOKEN"),
    )
    assert rec.get_json("/items", {"q": "a", "api_key": "k1"}) == {"items": [1, 2]}
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    saved = files[0].read_text()
    assert "super-secret-token" not in saved and "k1" not in saved and "Set-Cookie" not in saved

    def no_network(req):
        raise AssertionError("replay must not hit the network")

    rep = Demo(transport=httpx.MockTransport(no_network), fixture_mode="replay", fixtures_dir=tmp_path)
    # different api_key value still matches: credentials are excluded from the fixture key
    assert rep.get_json("/items", {"q": "a", "api_key": "k2"}) == {"items": [1, 2]}
    with pytest.raises(FixtureMissingError):
        rep.get_json("/items", {"q": "different"})


def test_repeated_query_params_and_auth_params(monkeypatch):
    from hf_model_scout.connectors import ApiKeyQueryEnv

    monkeypatch.setenv("DEMO_KEY", "k")
    seen = {}

    def handler(req):
        seen["filters"] = req.url.params.get_list("filter")
        seen["key"] = req.url.params.get("api_key")
        return httpx.Response(200, json=[1])

    conn, _ = make(handler, auth=ApiKeyQueryEnv("DEMO_KEY"))
    assert list(
        conn.paginate("/m", [("filter", "de"), ("filter", "license:mit")], paginator=LinkHeaderPagination())
    ) == [1]
    assert seen == {"filters": ["de", "license:mit"], "key": "k"}


def test_replay_is_not_throttled(tmp_path):
    class Slow(Demo):
        requests_per_second = 1.0

    sleeps: list[float] = []
    rec = Slow(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})),
        fixture_mode="record",
        fixtures_dir=tmp_path,
        sleep=sleeps.append,
    )
    rec.get_json("/a")
    rec.get_json("/b")
    assert sleeps  # real calls are spaced
    sleeps.clear()
    rep = Slow(fixture_mode="replay", fixtures_dir=tmp_path, sleep=sleeps.append)
    rep.get_json("/a")
    rep.get_json("/b")
    assert sleeps == []


def test_recorded_bodies_scrub_sensitive_keys():
    from hf_model_scout.connectors.fixtures import scrub_body

    out = json.loads(scrub_body('{"access_token": "abc", "items": [{"email": "j@x.io", "id": 1}]}'))
    assert out == {"access_token": "REDACTED", "items": [{"email": "REDACTED", "id": 1}]}
    assert scrub_body("not json") == "not json"
