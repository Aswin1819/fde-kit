"""Hub connector tests. Friction-point tests use MockTransport; the rest replay recorded fixtures."""

import httpx
import pytest

from hf_model_scout.connectors.hub import (
    KNOWN_TASKS,
    MAX_LIMIT,
    HuggingFaceHubConnector,
    ModelNotFoundOrPrivate,
    UnknownTaskError,
)


def mock_hub(handler):
    return HuggingFaceHubConnector(transport=httpx.MockTransport(handler), fixture_mode="off", sleep=lambda s: None)


def test_language_goes_in_filter_not_language_param():  # F1
    seen = {}

    def handler(req):
        seen["params"] = req.url.params
        return httpx.Response(200, json=[])

    mock_hub(handler).search_models(task="text-classification", language="de", license_tag="mit")
    assert seen["params"].get_list("filter") == ["de", "license:mit"]  # F2 too
    assert "language" not in seen["params"] and "license" not in seen["params"]
    assert "cardData" not in seen["params"].get_list("expand[]")  # F8


def test_naive_query_uses_the_ignored_param():
    seen = {}

    def handler(req):
        seen["params"] = req.url.params
        return httpx.Response(200, json=[])

    mock_hub(handler).search_models_naive(task="summarization", language="fr")
    assert seen["params"]["language"] == "fr" and "filter" not in seen["params"]


def test_unknown_task_fails_loudly_instead_of_empty_list():  # F3
    called = []
    hub = mock_hub(lambda req: called.append(1) or httpx.Response(200, json=[]))
    with pytest.raises(UnknownTaskError, match="silently"):
        hub.search_models(task="text-clasification")
    assert not called


def test_anonymous_401_on_model_info_means_missing_or_private(monkeypatch):  # F4
    monkeypatch.delenv("HF_TOKEN", raising=False)
    hub = mock_hub(lambda req: httpx.Response(401, json={"error": "Invalid username or password."}))
    with pytest.raises(ModelNotFoundOrPrivate, match="does not exist or is private"):
        hub.model_info("nope/does-not-exist")


def test_limit_is_capped_and_link_pagination_followed():  # F5
    seen = []

    def handler(req):
        seen.append(req.url.params.get("limit"))
        if "cursor" in req.url.params:
            return httpx.Response(200, json=[{"id": "b/2"}])
        return httpx.Response(
            200,
            json=[{"id": "a/1"}],
            headers={"Link": '<https://huggingface.co/api/models?cursor=xyz&limit=1000>; rel="next"'},
        )

    rows = mock_hub(handler).search_models(task="summarization", limit=5000)
    assert seen[0] == str(MAX_LIMIT) and [r["id"] for r in rows] == ["a/1", "b/2"]


def test_ietf_ratelimit_header_triggers_pause():  # F6
    sleeps = []
    clock = [0.0]

    def handler(req):
        return httpx.Response(200, json=[], headers={"RateLimit": '"api";r=0;t=12'})

    def sleep(s):
        sleeps.append(s)
        clock[0] += s

    hub = HuggingFaceHubConnector(
        transport=httpx.MockTransport(handler), fixture_mode="off", sleep=sleep, clock=lambda: clock[0]
    )
    hub.search_models(task="summarization")
    hub.search_models(task="summarization")
    assert 12.0 in sleeps


def test_replayed_fixture_has_real_hub_shape():
    with HuggingFaceHubConnector(fixture_mode="replay") as hub:
        rows = hub.search_models(task="text-classification", language="de", limit=25)
    assert len(rows) == 25
    assert all(r["pipeline_tag"] == "text-classification" for r in rows)
    assert sum("de" in r["tags"] or "multilingual" in r["tags"] for r in rows) >= 20


def test_known_tasks_are_lowercase_hub_tags():
    assert all(t == t.lower() and " " not in t for t in KNOWN_TASKS)
