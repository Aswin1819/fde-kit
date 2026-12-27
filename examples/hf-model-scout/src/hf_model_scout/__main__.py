"""CLI: python -m hf_model_scout "We need to transcribe German sales calls, commercial, under 1B params"."""

from __future__ import annotations

import argparse
import json
import sys

from .connectors.errors import ConnectorError
from .console import utf8_stdio
from .llm import LLMError
from .observability import configure_logging
from .scout import ScoutInputError, render_markdown, scout

#: Exit codes: 0 shortlist found, 1 nothing passed the filters, 2 bad input, 3 the Hub or the LLM failed.
EXIT_EMPTY, EXIT_USAGE, EXIT_BACKEND = 1, 2, 3


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="hf_model_scout", description=__doc__)
    ap.add_argument("use_case", help="plain-English description of the ML need")
    ap.add_argument("--top", type=int, default=5, help="how many models to return (1-10)")
    ap.add_argument("--json", action="store_true", help="print raw JSON instead of markdown")
    args = ap.parse_args(argv)
    if not 1 <= args.top <= 10:
        ap.error("--top must be between 1 and 10")
    configure_logging(fmt="text", level="WARNING")
    try:
        result = scout(args.use_case, top_k=args.top)
    except ScoutInputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except (LLMError, ConnectorError) as exc:  # login expired, CLI missing, Hub down, rate limited...
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_BACKEND
    sys.stdout.reconfigure(encoding="utf-8")  # model ids/descriptions can contain non-ASCII
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render_markdown(result))
    return 0 if result["shortlist"] else EXIT_EMPTY


if __name__ == "__main__":
    raise SystemExit(main())
