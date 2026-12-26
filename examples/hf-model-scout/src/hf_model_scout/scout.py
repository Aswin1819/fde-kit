"""Model Scout: plain-English use case -> license-safe shortlist of open models on the Hugging Face Hub.

Pipeline (LLM only where judgment is needed; everything checkable is code):

    use case --Claude--> Requirements (task, languages, commercial?, size cap, keywords)
             --Hub API--> candidates (filter=<lang> not language=, Link pagination, RateLimit-aware)
             --code-----> license policy + size/language filters + ranking   (deterministic, testable)
             --Claude--> rationale for the top candidates (ids validated against the candidate list)
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from .connectors.errors import ConnectorError
from .connectors.hub import KNOWN_TASKS, HuggingFaceHubConnector
from .licenses import classify, commercially_usable, extract_license
from .llm import LLMClient, complete_json, get_llm, session
from .observability import get_logger, span

log = get_logger("scout")
MAX_LICENSE_LOOKUPS = 4

ISO_LANGS = {
    "en",
    "de",
    "fr",
    "es",
    "it",
    "pt",
    "nl",
    "sv",
    "da",
    "no",
    "fi",
    "pl",
    "cs",
    "ro",
    "hu",
    "el",
    "tr",
    "ru",
    "uk",
    "ar",
    "he",
    "fa",
    "hi",
    "bn",
    "ta",
    "te",
    "mr",
    "ur",
    "gu",
    "kn",
    "ml",
    "pa",
    "zh",
    "ja",
    "ko",
    "vi",
    "th",
    "id",
    "ms",
    "tl",
    "sw",
    "yo",
    "am",
    "ca",
    "eu",
    "gl",
    "bg",
    "hr",
    "sr",
    "sk",
    "sl",
    "lt",
    "lv",
    "et",
}
LANG_NAMES = {
    "english": "en",
    "german": "de",
    "french": "fr",
    "spanish": "es",
    "italian": "it",
    "portuguese": "pt",
    "dutch": "nl",
    "swedish": "sv",
    "polish": "pl",
    "turkish": "tr",
    "russian": "ru",
    "ukrainian": "uk",
    "arabic": "ar",
    "hebrew": "he",
    "persian": "fa",
    "hindi": "hi",
    "bengali": "bn",
    "tamil": "ta",
    "telugu": "te",
    "marathi": "mr",
    "urdu": "ur",
    "chinese": "zh",
    "mandarin": "zh",
    "japanese": "ja",
    "korean": "ko",
    "vietnamese": "vi",
    "thai": "th",
    "indonesian": "id",
    "swahili": "sw",
    "greek": "el",
    "czech": "cs",
    "romanian": "ro",
    "finnish": "fi",
    "danish": "da",
    "norwegian": "no",
}

REQUIREMENTS_SYSTEM = f"""You turn a product team's description of an ML need into search requirements for the Hugging Face Hub.
Reply with JSON only, exactly these keys:
{{"task": "<one pipeline tag>", "alt_tasks": ["<pipeline tag>", ...], "languages": ["<ISO 639-1 code>", ...],
  "commercial_use": true|false, "max_params_b": <number or null>, "keywords": ["<word>", ...],
  "summary": "<one sentence>"}}
Rules:
- task must be one of: {", ".join(sorted(KNOWN_TASKS))}.
  Embeddings / semantic search / RAG retrieval -> sentence-similarity. Reranking -> text-ranking.
  Chat, drafting, code, agents -> text-generation. Transcription -> automatic-speech-recognition.
- alt_tasks: 0-1 other pipeline tags whose models can also do the job. When the categories are the team's
  own (urgency, routing to queues, topics, intents, fraud) rather than a standard set like sentiment or
  toxicity, add "zero-shot-classification": those models take arbitrary labels without training data.
- languages: ISO 639-1 codes of the text/speech the model must handle. Empty list if not stated. Include "en" only if English is stated.
- commercial_use: true unless the text clearly says research, academic, personal or non-commercial use.
- max_params_b: a size cap in billions of parameters if the text states one or a hardware limit that implies one
  (e.g. "under 500M parameters" -> 0.5); otherwise null.
- keywords: 0-2 single lowercase words likely to appear in the repo name of a model built for this exact job
  (e.g. "toxic", "ner", "legal", "medical", "finance", "intent"). Never generic words like "model", "text",
  "fast", and never the language name."""

RATIONALE_SYSTEM = """You are an ML engineer advising a product team. From the CANDIDATES (facts from the Hugging Face Hub
and a license policy already applied in code), pick up to TOP_K models that best fit the REQUIREMENTS, best first.
Fit to the job comes first: a model trained for a different job (a sentiment model for an urgency or routing
classifier) is not a fit, however popular. The id, task, hints (tags and training datasets) show what each
model does. Return fewer than TOP_K rather than pad the list with weak fits. If no candidate does the exact
job, pick the best bases to fine-tune (or zero-shot classifiers) and say so plainly in "why" and "risks".
Use only ids from CANDIDATES. Ground every claim in the given facts; do not invent benchmarks.
Be brief: the reader sees each model's facts next to your text. "why" is one sentence (max 140 chars) on fit,
citing the deciding facts; "risks" has at most 3 items of max 70 chars, most important first.
Reply with JSON only: {"shortlist": [{"id": "<candidate id>", "why": "<max 140 chars>",
"risks": ["<max 70 chars>", ...]}]}"""


#: Shapes checked before the code-side validation; a mismatch gets one retry that names the problem.
REQUIREMENTS_SCHEMA = {
    "type": "object",
    "required": ["task", "languages", "commercial_use"],
    "properties": {
        "task": {"type": "string"},
        "languages": {"type": "array", "items": {"type": "string"}},
        "commercial_use": {"type": "boolean"},
        "max_params_b": {"type": ["number", "string", "null"]},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "alt_tasks": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
}
RATIONALE_SCHEMA = {
    "type": "object",
    "required": ["shortlist"],
    "properties": {
        "shortlist": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "why"],
                "properties": {"id": {"type": "string"}, "why": {"type": "string"}, "risks": {"type": "array"}},
            },
        }
    },
}


@dataclass
class Requirements:
    task: str
    languages: list[str] = field(default_factory=list)
    commercial_use: bool = True
    max_params_b: float | None = None
    keywords: list[str] = field(default_factory=list)
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    alt_tasks: list[str] = field(default_factory=list)

    @property
    def tasks(self) -> list[str]:
        """The main task first, then any alternative tasks whose models can do the job."""
        return [self.task, *(t for t in self.alt_tasks if t != self.task)]

    @property
    def primary_language(self) -> str | None:
        """Language used as a Hub filter: the first non-English one (English is under-tagged on the Hub)."""
        return next((lang for lang in self.languages if lang != "en"), None)


@dataclass
class Candidate:
    id: str
    task: str | None
    downloads: int
    likes: int
    license: str | None
    license_class: str
    gated: bool
    params_b: float | None
    languages: list[str]
    last_modified: str | None
    score: float = 0.0
    flags: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    language_match: bool | None = None
    size_from_name: bool = False

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.id}"


# ---------------------------------------------------------------- requirements
def _validate_requirements(raw: dict[str, Any]) -> Requirements:
    warnings = []
    task = str(raw.get("task", "")).strip().lower()
    if task not in KNOWN_TASKS:
        warnings.append(f"model proposed unknown task {task!r}; fell back to text-generation")
        task = "text-generation"
    langs = []
    for lang in raw.get("languages") or []:
        name = str(lang).strip().lower()
        # Only exact codes or known names: cutting "tlh" (Klingon) to "tl" used to search for Tagalog.
        code = LANG_NAMES.get(name, name)
        if code in ISO_LANGS:
            if code not in langs:
                langs.append(code)
        elif name:
            warnings.append(f"language {lang!r} has no Hub language tag; results are not filtered by it")
    max_b = raw.get("max_params_b")
    try:
        max_b = float(max_b) if max_b not in (None, "", "null") else None
    except (TypeError, ValueError):
        max_b = None
    kws = [re.sub(r"[^a-z0-9\-]", "", str(k).lower()) for k in (raw.get("keywords") or [])][:2]
    alt = [str(t).strip().lower() for t in (raw.get("alt_tasks") or [])]
    alt_tasks = [t for t in alt if t in KNOWN_TASKS and t != task][:1]
    return Requirements(
        task=task,
        languages=langs,
        commercial_use=bool(raw.get("commercial_use", True)),
        max_params_b=max_b,
        keywords=[k for k in kws if len(k) >= 3],
        summary=str(raw.get("summary", ""))[:300],
        warnings=warnings,
        alt_tasks=alt_tasks,
    )


def parse_requirements(use_case: str, llm: LLMClient) -> Requirements:
    with span("scout.parse_requirements"):
        raw = complete_json(
            llm,
            system=REQUIREMENTS_SYSTEM,
            prompt=f"USE CASE:\n{use_case}",
            max_tokens=2000,
            schema=REQUIREMENTS_SCHEMA,
        )
        return _validate_requirements(raw if isinstance(raw, dict) else {})


# ---------------------------------------------------------------- candidates
_TAG_NOISE = re.compile(
    r"^(?:license:|region:|base_model:|arxiv:|doi:|endpoints|autotrain|safetensors|pytorch|tf$|jax|onnx|gguf|"
    r"transformers|sentence-transformers|model-index|generated_from|text-embeddings-inference|deploy:|eval-results)"
)


def _hints(tags: list[str], task: str | None) -> list[str]:
    """Up to 6 tags that say what a model does (topic tags and training datasets), not how it is packaged."""
    out = []
    for t in tags:
        if t in ISO_LANGS or t == task or t == "multilingual" or _TAG_NOISE.match(t):
            continue
        out.append(t.removeprefix("dataset:"))
        if len(out) == 6:
            break
    return out


#: "Hy-MT3-1.8B-GGUF" -> 1.8, "Vela-2.0-0.3B" -> 0.3, "MiniLM-300M" -> 0.3. GGUF repos often lack metadata.
_SIZE_IN_NAME = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*([bm])(?![a-z])", re.I)


def params_from_name(model_id: str) -> float | None:
    """Parameter count (billions) written in a model's name, or None. Used only when metadata is missing."""
    found = _SIZE_IN_NAME.findall(model_id.rsplit("/", 1)[-1])
    if not found:
        return None
    value, unit = found[-1]
    return round(float(value) / (1000 if unit.lower() == "m" else 1), 3)


def _to_candidate(m: dict[str, Any]) -> Candidate:
    lic = extract_license(m)
    tags = [t for t in (m.get("tags") or []) if isinstance(t, str)]
    total = (m.get("safetensors") or {}).get("total")
    estimated = None if total else params_from_name(m["id"])
    return Candidate(
        id=m["id"],
        task=m.get("pipeline_tag"),
        downloads=int(m.get("downloads") or 0),
        likes=int(m.get("likes") or 0),
        license=lic,
        license_class=classify(lic),
        gated=bool(m.get("gated")),
        params_b=round(total / 1e9, 3) if total else estimated,
        size_from_name=estimated is not None,
        languages=[t for t in tags if t in ISO_LANGS] + (["multilingual"] if "multilingual" in tags else []),
        last_modified=m.get("lastModified"),
        hints=_hints(tags, m.get("pipeline_tag")),
    )


def gather_candidates(req: Requirements, hub: HuggingFaceHubConnector) -> tuple[list[Candidate], list[str]]:
    warnings: list[str] = []
    lang = req.primary_language
    with span("scout.gather_candidates", task=req.task, language=lang):
        found = hub.search_models(task=req.task, language=lang, limit=25)
        if req.keywords:
            found += hub.search_models(task=req.task, search=req.keywords[0], limit=15)
        for alt in req.alt_tasks:
            found += hub.search_models(task=alt, language=lang, limit=15)
        if lang and len(found) < 5:
            warnings.append(
                f"only {len(found)} '{req.task}' models are tagged '{lang}'; widened the search "
                f"(language unverified for the extra results)"
            )
            found += hub.search_models(task=req.task, limit=25)
    seen: dict[str, Candidate] = {}
    for m in found:
        if m.get("id") and m["id"] not in seen:
            seen[m["id"]] = _to_candidate(m)
    # F7/F8: "other" licenses hide the real name in cardData, which list queries don't carry.
    # Resolve the most-downloaded few (each costs one call against the 500/300 s budget).
    others = sorted((c for c in seen.values() if c.license == "other"), key=lambda c: -c.downloads)
    for c in others[:MAX_LICENSE_LOOKUPS]:
        try:
            info = hub.model_info(c.id)
        except ConnectorError as exc:
            warnings.append(f"license lookup failed for {c.id}: {type(exc).__name__}")
            continue
        c.license = extract_license(info)
        c.license_class = classify(c.license)
    return list(seen.values()), warnings


def _age_days(iso: str | None, today: dt.date) -> int | None:
    if not iso:
        return None
    try:
        return (today - dt.date.fromisoformat(iso[:10])).days
    except ValueError:
        return None


def filter_and_rank(
    cands: list[Candidate], req: Requirements, today: dt.date | None = None
) -> tuple[list[Candidate], dict[str, int]]:
    today = today or dt.date.today()
    lang = req.primary_language
    excluded: dict[str, int] = {}
    kept: list[Candidate] = []

    def drop(reason: str) -> None:
        excluded[reason] = excluded.get(reason, 0) + 1

    for c in cands:
        if c.task not in req.tasks:
            drop("task_mismatch")
            continue
        if req.commercial_use and not commercially_usable(c.license_class):
            drop(f"license_{c.license_class}")
            continue
        if req.max_params_b is not None and c.params_b is not None and c.params_b > req.max_params_b:
            drop("too_large")
            continue
        lang_match = False
        if lang:
            real_langs = [x for x in c.languages if x != "multilingual"]
            if lang in c.languages or "multilingual" in c.languages:
                lang_match = True
            elif real_langs:
                drop("language_mismatch")
                continue
            else:
                c.flags.append("language unverified (no language tags)")
        if c.license_class == "conditional":
            c.flags.append(f"license '{c.license}' allows commercial use with conditions: review terms")
        if c.gated:
            c.flags.append("gated: accept terms on the Hub before download")
        if req.max_params_b is not None and c.params_b is None:
            c.flags.append("size unknown (no safetensors metadata)")
        elif c.size_from_name:
            c.flags.append("size read from the model name (no safetensors metadata)")
        age = _age_days(c.last_modified, today)
        if age is not None and age > 730:
            c.flags.append(f"not updated in {age // 365} years")
        c.language_match = lang_match if lang else None
        keyword_hit = any(k in c.id.lower() for k in req.keywords)
        c.score = round(
            math.log10(c.downloads + 1)
            + 0.5 * math.log10(c.likes + 1)
            + (1.0 if lang_match else 0.0)
            + (0.75 if keyword_hit else 0.0)
            + (0.5 if age is not None and age <= 365 else 0.0)
            - (0.5 if c.license_class == "conditional" else 0.0),
            3,
        )
        kept.append(c)
    kept.sort(key=lambda c: (-c.score, c.id))
    return kept, excluded


# ---------------------------------------------------------------- rationale
def _facts(c: Candidate) -> dict[str, Any]:
    return {
        "id": c.id,
        "task": c.task,
        "hints": c.hints,
        "supports_requested_language": c.language_match,
        "license": c.license,
        "license_class": c.license_class,
        "downloads": c.downloads,
        "likes": c.likes,
        "params_b": c.params_b,
        "languages": c.languages[:8],
        "last_modified": (c.last_modified or "")[:10],
        "flags": c.flags,
    }


def write_rationale(
    req: Requirements, ranked: list[Candidate], llm: LLMClient, top_k: int
) -> tuple[list[dict[str, Any]], int]:
    """Returns (shortlist, hallucinated_id_count)."""
    if not ranked:
        return [], 0
    by_id = {c.id: c for c in ranked}
    prompt = (
        f"TOP_K: {top_k}\nREQUIREMENTS:\n{json.dumps(asdict(req), ensure_ascii=False)}\n\n"
        f"CANDIDATES:\n{json.dumps([_facts(c) for c in ranked], ensure_ascii=False)}"
    )
    with span("scout.write_rationale", candidates=len(ranked)):
        raw = complete_json(llm, system=RATIONALE_SYSTEM, prompt=prompt, max_tokens=4000, schema=RATIONALE_SCHEMA)
    picks = raw.get("shortlist", []) if isinstance(raw, dict) else []
    shortlist, hallucinated, used = [], 0, set()
    for p in picks:
        cid = p.get("id") if isinstance(p, dict) else None
        if cid not in by_id:
            hallucinated += 1
            continue
        if cid in used:
            continue
        used.add(cid)
        c = by_id[cid]
        risks = [str(r)[:160] for r in (p.get("risks") or []) if r][:4]
        shortlist.append(
            {**_facts(c), "url": c.url, "score": c.score, "why": str(p.get("why", ""))[:240], "risks": risks}
        )
        if len(shortlist) >= top_k:
            break
    if not shortlist:  # model returned nothing usable: fall back to the deterministic ranking
        log.warning("rationale step returned no valid ids; using ranking only")
        shortlist = [
            {**_facts(c), "url": c.url, "score": c.score, "why": "ranked by downloads, likes and fit", "risks": c.flags}
            for c in ranked[:top_k]
        ]
    return shortlist, hallucinated


# ---------------------------------------------------------------- entry point
class ScoutInputError(ValueError):
    """The use case is too short or too long to act on. Raised before any LLM or Hub call."""


MIN_USE_CASE_CHARS = 12  # letters/digits: counts CJK text, which has no spaces, fairly
MAX_USE_CASE_CHARS = 4000


def check_use_case(use_case: str) -> str:
    text = " ".join(str(use_case or "").split())
    if len(re.findall(r"\w", text)) < MIN_USE_CASE_CHARS:
        raise ScoutInputError(
            "describe the job in a sentence, e.g. "
            '"Classify German support tickets by urgency, commercial, self-hosted".'
        )
    if len(text) > MAX_USE_CASE_CHARS:
        raise ScoutInputError(f"the use case is {len(text)} characters; keep it under {MAX_USE_CASE_CHARS}.")
    return text


def scout(
    use_case: str,
    *,
    llm: LLMClient | None = None,
    hub: HuggingFaceHubConnector | None = None,
    top_k: int = 5,
    rationale_pool: int = 20,
    today: dt.date | None = None,
) -> dict[str, Any]:
    from .fake import fake_responder

    use_case = check_use_case(use_case)
    llm = llm or get_llm(fake_responder)
    own_hub = hub is None
    hub = hub or HuggingFaceHubConnector()
    try:
        with span("scout.run", llm=llm.name), session(llm) as s:  # claude_code: one CLI start for both calls
            calls_before = hub.request_count
            req = parse_requirements(use_case, s)
            cands, warnings = gather_candidates(req, hub)
            ranked, excluded = filter_and_rank(cands, req, today)
            shortlist, hallucinated = write_rationale(req, ranked[:rationale_pool], s, top_k)
            if not shortlist:
                warnings.append("no candidate passed the filters; loosen the size cap or license requirement")
            return {
                "use_case": use_case,
                "requirements": asdict(req),
                "shortlist": shortlist,
                "considered": len(cands),
                "excluded": excluded,
                "warnings": req.warnings + warnings,
                "hallucinated_ids": hallucinated,
                "hub_calls": hub.request_count - calls_before,
                "llm": llm.name,
            }
    finally:
        if own_hub:
            hub.close()


def render_markdown(result: dict[str, Any]) -> str:
    r = result["requirements"]
    lines = [
        "# Model shortlist",
        "",
        f"> {result['use_case']}",
        "",
        f"**Task:** `{r['task']}`  **Languages:** {', '.join(r['languages']) or 'any'}  "
        f"**Commercial use:** {'yes' if r['commercial_use'] else 'no'}  "
        f"**Max size:** {str(r['max_params_b']) + 'B' if r['max_params_b'] else 'none'}",
        "",
    ]
    if not result["shortlist"]:
        lines.append("_No models passed the filters._")
    for i, m in enumerate(result["shortlist"], 1):
        size = f"{m['params_b']}B params" if m.get("params_b") else "size n/a"
        lines += [
            f"## {i}. [{m['id']}]({m['url']})",
            f"{m['license'] or 'no license'} ({m['license_class']}) | {m['downloads']:,} downloads | "
            f"{m['likes']:,} likes | {size} | updated {m['last_modified'] or 'n/a'}",
            "",
            m["why"],
        ]
        if m.get("risks"):
            lines.append("Risks: " + "; ".join(m["risks"]))
        lines.append("")
    excl = ", ".join(f"{k}={v}" for k, v in sorted(result["excluded"].items())) or "none"
    lines += [
        "---",
        f"Considered {result['considered']} models, excluded: {excl}. "
        f"Hub calls: {result['hub_calls']}. LLM: {result['llm']}.",
    ]
    for w in result["warnings"]:
        lines.append(f"> warning: {w}")
    return "\n".join(lines) + "\n"
