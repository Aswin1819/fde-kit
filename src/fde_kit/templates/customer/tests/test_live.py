"""Live tests hit the real __CUSTOMER__ API. Skipped by default.

Record or refresh fixtures:   FDE_FIXTURES=record pytest -m live
(on Windows PowerShell:       $env:FDE_FIXTURES="record"; pytest -m live)
"""

import os

import pytest

from __PACKAGE__.connectors.customer import (
    __CLASS__Connector,
)


@pytest.mark.live
def test_list_records_live(monkeypatch):
    monkeypatch.setenv("FDE_FIXTURES", os.environ.get("FDE_FIXTURES_LIVE", "record"))
    with __CLASS__Connector() as api:  # TODO(fde): adjust to a real endpoint
        rows = list(api.list_records(limit=5))
    assert isinstance(rows, list)
