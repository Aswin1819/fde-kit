"""Live tests hit the real Hugging Face Hub. Skipped by default.

Refresh fixtures:  FDE_FIXTURES=record pytest -m live
(PowerShell:       $env:FDE_FIXTURES="record"; pytest -m live)
"""

import os

import pytest

from hf_model_scout.connectors.hub import HuggingFaceHubConnector, ModelNotFoundOrPrivate


@pytest.mark.live
def test_live_search_and_friction_points(monkeypatch):
    monkeypatch.setenv("FDE_FIXTURES", os.environ.get("FDE_FIXTURES_LIVE", "off"))
    with HuggingFaceHubConnector() as hub:
        de = hub.search_models(task="text-classification", language="de", limit=10)
        naive = hub.search_models_naive(task="text-classification", language="de", limit=10)
        unfiltered = hub.search_models_naive(task="text-classification", language=None, limit=10)
        assert [m["id"] for m in naive] == [m["id"] for m in unfiltered]  # F1 still true?
        assert [m["id"] for m in de] != [m["id"] for m in naive]
        assert hub.last_rate_limit.remaining is not None  # F6 header still parsed
        with pytest.raises(ModelNotFoundOrPrivate):  # F4 still true?
            hub.model_info("this-org-does-not-exist-123/nope")
