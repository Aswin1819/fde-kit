"""__CUSTOMER__ API connector. TODO(fde): point this at the real API.

Fill in after reading the customer's API docs (see docs/CUSTOMER_BRIEF.md):
1. ``base_url`` and the auth strategy + env var name (add it to .env.example)
2. the pagination strategy their list endpoints use
3. ``requests_per_second`` a bit under their documented limit
4. one thin, typed method per endpoint the workflow needs
Then record fixtures once: ``FDE_FIXTURES=record pytest -m live``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from .auth import OptionalBearerTokenEnv
from .base import RestConnector
from .pagination import CursorPagination


class __CLASS__Connector(RestConnector):
    name = "__SLUG__"
    base_url = "https://api.example.com/v1"  # TODO(fde): real base URL
    auth = OptionalBearerTokenEnv("__ENV_PREFIX___API_TOKEN")
    paginator = CursorPagination(items_path="data", cursor_path="next_cursor", cursor_param="cursor")
    requests_per_second = 5.0

    def list_records(self, *, limit: int = 100, **filters: Any) -> Iterator[dict]:
        """Example list endpoint; rename to the customer's resource."""
        return self.paginate("/records", {"limit": min(limit, 100), **filters}, max_items=limit)

    def get_record(self, record_id: str) -> dict:
        return self.get_json(f"/records/{record_id}")

    def create_note(self, record_id: str, text: str) -> dict:
        """Example write: idempotency key is derived from the body, so retries are safe."""
        return self.post_json(f"/records/{record_id}/notes", {"text": text})
