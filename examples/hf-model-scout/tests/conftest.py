import pytest

from hf_model_scout.llm import ClaudeCodeClient
from hf_model_scout.observability import SPAN_SINK


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """Tests never hit the network or a real LLM unless marked `live`."""
    monkeypatch.setenv("FDE_FIXTURES", "replay")
    monkeypatch.setenv("FDE_FAKE_LLM", "1")
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    ClaudeCodeClient.reset_budget()
    SPAN_SINK.clear()
    yield


def pytest_collection_modifyitems(config, items):
    if config.getoption("-m") and "live" in config.getoption("-m"):
        return
    skip_live = pytest.mark.skip(reason="live test: run with -m live (and FDE_FIXTURES=record to refresh fixtures)")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)
