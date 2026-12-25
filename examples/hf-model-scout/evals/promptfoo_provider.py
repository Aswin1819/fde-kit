"""promptfoo Python provider: promptfoo calls call_api(prompt, options, context)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hf_model_scout.scout import scout  # noqa: E402


def call_api(prompt, options, context):
    result = scout(context.get("vars", {}).get("use_case", prompt))
    return {"output": json.dumps({"requirements": result["requirements"], "shortlist": result["shortlist"]})}
