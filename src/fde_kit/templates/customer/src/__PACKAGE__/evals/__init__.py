"""Eval harness: JSONL datasets, rule + LLM-as-judge scorers, markdown/JSON reports, CI gate."""

from .dataset import EvalCase, load_dataset, subset
from .harness import EvalReport, check_gate, run_eval
from .scorers import LLMJudge, Score

__all__ = ["EvalCase", "load_dataset", "subset", "EvalReport", "check_gate", "run_eval", "LLMJudge", "Score"]
