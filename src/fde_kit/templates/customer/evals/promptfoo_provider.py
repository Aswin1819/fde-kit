"""promptfoo Python provider: promptfoo calls call_api(prompt, options, context)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from __PACKAGE__.workflow import summarize_record  # noqa: E402


def call_api(prompt, options, context):
    vars_ = context.get("vars", {})
    result = summarize_record({"id": vars_.get("id"), "text": vars_.get("text", prompt)})
    return {"output": json.dumps(result)}
