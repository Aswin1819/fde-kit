"""Deterministic license policy. The LLM never decides whether a license is usable.

Classes:
  permissive      commercial use allowed, attribution-style terms (Apache, MIT, BSD, CC-BY)
  conditional     commercial use allowed with extra terms to review (Llama, Gemma, OpenRAIL,
                  copyleft, share-alike, custom "other" licenses we recognise)
  non_commercial  research / non-commercial only (CC-BY-NC*, OPT, research-only)
  unknown         no license metadata, or "other" with no name: treat as unusable until a human reads it

This is an engineering triage, not legal advice; the memo says so too.
"""

from __future__ import annotations

from typing import Any

PERMISSIVE = {
    "apache-2.0",
    "mit",
    "bsd",
    "bsd-2-clause",
    "bsd-3-clause",
    "bsd-3-clause-clear",
    "isc",
    "zlib",
    "cc0-1.0",
    "unlicense",
    "cc-by-2.0",
    "cc-by-2.5",
    "cc-by-3.0",
    "cc-by-4.0",
    "afl-3.0",
    "ecl-2.0",
    "artistic-2.0",
    "bsl-1.0",
    "postgresql",
    "pddl",
    "odc-by",
    "openmdw-1.1",
    "wtfpl",
    "ms-pl",
}
CONDITIONAL = {
    "llama2",
    "llama3",
    "llama3.1",
    "llama3.2",
    "llama3.3",
    "llama4",
    "gemma",
    "openrail",
    "openrail++",
    "creativeml-openrail-m",
    "bigscience-openrail-m",
    "bigscience-bloom-rail-1.0",
    "bigcode-openrail-m",
    "cc-by-sa-3.0",
    "cc-by-sa-4.0",
    "cc-by-nd-4.0",
    "gpl",
    "gpl-2.0",
    "gpl-3.0",
    "lgpl",
    "lgpl-2.1",
    "lgpl-3.0",
    "lgpl-lr",
    "agpl-3.0",
    "mpl-2.0",
    "epl-2.0",
    "eupl-1.1",
    "eupl-1.2",
    "osl-3.0",
    "odbl",
    "tongyi-qianwen",
    "qwen",
    "deepseek",
    "deepseek-license",
    "apple-amlr",
    "nvidia-open-model-license",
    "health-ai-developer-foundations",
    "c-uda",
    "cdla-permissive-2.0",
    "cdla-sharing-1.0",
    "h-research",
}
NON_COMMERCIAL_PREFIXES = ("cc-by-nc",)
NON_COMMERCIAL = {
    "opt-license",
    "research-only",
    "apple-ascl",
    "llama-research",
    "fair-noncommercial-research-license",
    "mnpl",
    "deepfloyd-if-license",
    "intel-research",
}


def extract_license(model: dict[str, Any]) -> str | None:
    """F7: license may be in cardData.license (str or list), cardData.license_name, or a `license:` tag."""
    card = model.get("cardData") or {}
    lic = card.get("license")
    if isinstance(lic, list):
        lic = lic[0] if lic else None
    if isinstance(lic, str) and lic.lower() == "other" and card.get("license_name"):
        return str(card["license_name"]).lower()
    if isinstance(lic, str) and lic:
        return lic.lower()
    for tag in model.get("tags") or []:
        if isinstance(tag, str) and tag.startswith("license:"):
            return tag.split(":", 1)[1].lower()
    return None


def classify(license_id: str | None) -> str:
    if not license_id or license_id == "other":
        return "unknown"
    lid = license_id.lower()
    if lid in PERMISSIVE:
        return "permissive"
    if (
        lid in NON_COMMERCIAL
        or lid.startswith(NON_COMMERCIAL_PREFIXES)
        or "noncommercial" in lid
        or "non-commercial" in lid
    ):
        return "non_commercial"
    if lid in CONDITIONAL or lid.startswith(("llama", "gemma")) or "openrail" in lid:
        return "conditional"
    return "unknown"


def commercially_usable(license_class: str) -> bool:
    return license_class in {"permissive", "conditional"}
