"""Hugging Face Hub API connector (public, no account needed).

Every workaround below is a friction point found by probing the live API on
2026-12-24; each has a test in tests/test_hub_connector.py and a row in
docs/DEPLOYMENT_MEMO.md.

F1  ``language=de`` is silently ignored (any value, even ``zz``, returns the
    same results). The working filter is the bare tag: ``filter=de``.
F2  ``license=apache-2.0`` is silently ignored too; ``filter=license:apache-2.0`` works.
F3  An unknown ``pipeline_tag`` returns ``200 []``, indistinguishable from
    "no models". We validate tasks client-side against ``KNOWN_TASKS``.
F4  A model that doesn't exist returns ``401 Invalid username or password``
    to anonymous callers (it hides private repos), not 404. We map that to
    ``ModelNotFoundOrPrivate`` with an explanation.
F5  ``limit`` above 1000 is silently clamped; ``X-Total-Count`` is listed in
    ``Access-Control-Expose-Headers`` but never sent. We cap at 1000 and
    paginate through the ``Link`` header.
F6  Rate limits use the IETF draft structured header
    ``RateLimit: "api";r=497;t=47`` (500 requests / 300 s anonymous), which
    common retry helpers don't parse. The base connector does.
F7  The license is not a first-class field: it lives in ``tags``
    (``license:mit``) or ``cardData.license``, is sometimes ``other`` with the
    real name in ``cardData.license_name``, and is sometimes missing.
F8  ``expand[]=cardData`` cannot select sub-fields and includes ``model-index``
    benchmark tables: a 25-model page of ASR models measured 3.5 MB. We list
    without it and call ``model_info`` only for ``license:other`` models.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from .auth import OptionalBearerTokenEnv
from .base import RestConnector
from .errors import AuthError, ClientError, NotFoundError
from .pagination import LinkHeaderPagination

# The pipeline tags the Hub's task filter accepts (subset most relevant to app builders).
KNOWN_TASKS = frozenset(
    {
        "text-classification",
        "token-classification",
        "question-answering",
        "zero-shot-classification",
        "translation",
        "summarization",
        "text-generation",
        "fill-mask",
        "sentence-similarity",
        "feature-extraction",
        "text-ranking",
        "table-question-answering",
        "automatic-speech-recognition",
        "text-to-speech",
        "audio-classification",
        "image-classification",
        "object-detection",
        "image-segmentation",
        "image-to-text",
        "text-to-image",
        "image-text-to-text",
        "visual-question-answering",
        "zero-shot-image-classification",
        "document-question-answering",
        "depth-estimation",
        "video-classification",
        "image-feature-extraction",
    }
)

# F8: no `cardData` in list queries. It has no sub-field selection and drags in `model-index`
# benchmark tables: one 25-model ASR page measured 3.5 MB with it. License comes from tags; only
# `license:other` models get a follow-up model_info() call to read `cardData.license_name`.
LIST_FIELDS = ("downloads", "likes", "gated", "lastModified", "tags", "pipeline_tag", "safetensors")
MAX_LIMIT = 1000  # F5


class UnknownTaskError(ClientError):
    """F3: the Hub would return [] for this pipeline_tag instead of an error."""


class ModelNotFoundOrPrivate(NotFoundError):
    """F4: anonymous 401 from /api/models/{id} means 'missing or private', not bad credentials."""


class HuggingFaceHubConnector(RestConnector):
    name = "huggingface-hub"
    base_url = "https://huggingface.co"
    auth = OptionalBearerTokenEnv("HF_TOKEN")  # optional: higher limits + private repos when set
    paginator = LinkHeaderPagination()
    requests_per_second = 2.0  # 500 / 300 s = 1.67 rps sustained; the throttle + RateLimit header keep us under

    def search_models(
        self,
        *,
        task: str,
        language: str | None = None,
        search: str | None = None,
        license_tag: str | None = None,
        sort: str = "downloads",
        limit: int = 25,
        max_items: int | None = None,
        fields: tuple[str, ...] = LIST_FIELDS,
    ) -> list[dict[str, Any]]:
        if task not in KNOWN_TASKS:
            raise UnknownTaskError(
                f"Unknown pipeline_tag {task!r}: the Hub would silently return no models. "
                f"Use one of: {', '.join(sorted(KNOWN_TASKS))}"
            )
        filters = [f for f in (language, f"license:{license_tag}" if license_tag else None) if f]
        params: list[tuple[str, Any]] = [
            ("pipeline_tag", task),
            ("sort", sort),
            ("direction", -1),
            ("limit", min(limit, MAX_LIMIT)),
        ]
        params += [("filter", f) for f in filters]  # F1/F2: `filter=`, never `language=` / `license=`
        if search:
            params.append(("search", search))
        params += [("expand[]", f) for f in fields]
        return list(self.paginate("/api/models", params, max_items=max_items or limit))

    def search_models_naive(self, *, task: str, language: str | None = None, limit: int = 5) -> list[dict]:
        """What a first-time integrator writes from the parameter names alone (used as the eval baseline)."""
        params = {"pipeline_tag": task, "sort": "downloads", "direction": -1, "limit": limit}
        if language:
            params["language"] = language  # F1: silently ignored by the Hub
        query = list(params.items()) + [("expand[]", f) for f in LIST_FIELDS]
        return list(self.paginate("/api/models", query, max_items=limit))

    def model_info(self, repo_id: str) -> dict[str, Any]:
        try:
            return self.get_json(f"/api/models/{repo_id}")
        except AuthError as exc:
            if exc.status == 401 and not self.auth.headers():
                raise ModelNotFoundOrPrivate(
                    f"{repo_id!r} does not exist or is private (the Hub answers anonymous requests for "
                    f"either with 401 'Invalid username or password').",
                    status=401,
                ) from exc
            raise

    def iter_models(self, **kwargs: Any) -> Iterator[dict[str, Any]]:
        yield from self.search_models(**kwargs)
