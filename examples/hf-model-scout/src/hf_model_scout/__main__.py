"""CLI: python -m hf_model_scout "We need to transcribe German sales calls, commercial, under 1B params"."""

from __future__ import annotations

import argparse
import json
import sys

from .observability import configure_logging
from .scout import render_markdown, scout


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hf_model_scout", description=__doc__)
    ap.add_argument("use_case", help="plain-English description of the ML need")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--json", action="store_true", help="print raw JSON instead of markdown")
    args = ap.parse_args(argv)
    configure_logging(fmt="text", level="WARNING")
    result = scout(args.use_case, top_k=args.top)
    sys.stdout.reconfigure(encoding="utf-8")  # model ids/descriptions can contain non-ASCII
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render_markdown(result))
    return 0 if result["shortlist"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
