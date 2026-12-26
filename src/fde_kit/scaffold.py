"""Render the customer template tree into a new repo.

The template lives in ``fde_kit/templates/customer``. Rendering is deliberately
dumb: every text file and every path segment has these tokens replaced:

    __CUSTOMER__   display name, e.g. "Hugging Face"
    __SLUG__       kebab-case, e.g. "hugging-face"
    __PACKAGE__    python package, e.g. "hugging_face_fde"
    __CLASS__      PascalCase, e.g. "HuggingFace"
    __ENV_PREFIX__ env-var prefix, e.g. "HUGGING_FACE"
    __DATE__       ISO date of generation
    __KIT_VERSION__

Path segments starting with ``dot-`` become dotfiles (``dot-github`` ->
``.github``) so packaging tools don't drop hidden files from the wheel.
No Jinja: templates stay valid-looking Python you can read and grep.
"""

from __future__ import annotations

import datetime as _dt
import keyword
import os
import re
import shutil
import tempfile
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from . import __version__

TEMPLATE_NAME = "customer"
#: Longest slug built from a customer name. Long names made Windows paths pass 260 chars.
MAX_SLUG = 40
#: Letters that Unicode decomposition does not reduce to ASCII (NFKD handles é, ü, ó, ...).
_LETTERS = str.maketrans(
    {"ß": "ss", "Æ": "Ae", "æ": "ae", "Ø": "O", "ø": "o", "Œ": "Oe", "œ": "oe", "Ł": "L", "ł": "l"}
    | {"Đ": "D", "đ": "d", "Þ": "Th", "þ": "th"}
)
_SKIP_NAMES = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".DS_Store"}
_BINARY_SUFFIXES = {".png", ".gif", ".jpg", ".jpeg", ".ico", ".pdf"}


class ScaffoldError(Exception):
    """Raised for user-facing scaffolding problems (bad name, existing dir).

    ``hint`` is an optional next step shown under the error by the CLI.
    """

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True)
class Names:
    customer: str
    slug: str
    package: str
    class_name: str

    @classmethod
    def from_customer(cls, customer: str, package: str | None = None) -> Names:
        customer = customer.strip()
        # The display name is written into TOML strings and Python docstrings unescaped.
        if re.search(r'["\\`$]|[\x00-\x1f\x7f]', customer):
            raise ScaffoldError(
                f"Customer name {customer!r} contains quotes, backslashes, backticks, $ or control characters.",
                'Use plain letters, digits, spaces and simple punctuation, e.g. `fde-kit new "Acme AI"`.',
            )
        # "Café Olé" -> "Cafe Ole": accents fold to plain letters instead of disappearing.
        folded = unicodedata.normalize("NFKD", customer.translate(_LETTERS))
        ascii_name = folded.encode("ascii", "ignore").decode()
        words = _cap_words(re.findall(r"[A-Za-z0-9]+", ascii_name), MAX_SLUG)
        if not words:
            raise ScaffoldError(
                f"Customer name {customer!r} has no Latin letters or digits to build folder and package names from.",
                'Use the company or product name in Latin letters, e.g. `fde-kit new "Acme AI"`.',
            )
        slug = "-".join(w.lower() for w in words)
        pkg = package or (slug.replace("-", "_") + "_fde")
        if keyword.iskeyword(pkg):
            raise ScaffoldError(f"Package name {pkg!r} is a Python keyword.", f"Try `--package {pkg}_fde`.")
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", pkg):
            raise ScaffoldError(
                f"Package name {pkg!r} is not a valid lowercase Python identifier.",
                "Pass one explicitly, e.g. `--package acme_fde`.",
            )
        class_name = "".join(w[:1].upper() + w[1:] for w in words)
        if class_name[0].isdigit():
            class_name = "C" + class_name
        return cls(customer=customer, slug=slug, package=pkg, class_name=class_name)

    @property
    def env_prefix(self) -> str:
        """``ACME_AI``; prefixed with ``C_`` when it would start with a digit (not a valid env var name)."""
        prefix = self.slug.replace("-", "_").upper()
        return f"C_{prefix}" if prefix[0].isdigit() else prefix

    def tokens(self) -> dict[str, str]:
        return {
            "__CUSTOMER__": self.customer,
            "__SLUG__": self.slug,
            "__PACKAGE__": self.package,
            "__CLASS__": self.class_name,
            "__ENV_PREFIX__": self.env_prefix,
            "__DATE__": _dt.date.today().isoformat(),
            "__KIT_VERSION__": __version__,
        }


def _cap_words(words: list[str], limit: int) -> list[str]:
    """Keep whole words while the hyphen-joined slug fits in ``limit``; the first word is cut if needed."""
    kept: list[str] = []
    for w in words:
        if len("-".join([*kept, w])) > limit:
            break
        kept.append(w)
    if not kept and words:
        kept = [words[0][:limit]]
    return kept


def template_root() -> Path:
    root = resources.files("fde_kit") / "templates" / TEMPLATE_NAME
    return Path(str(root))


def render_text(text: str, tokens: dict[str, str]) -> str:
    for key, value in tokens.items():
        text = text.replace(key, value)
    return text


def _render_segment(segment: str, tokens: dict[str, str]) -> str:
    if segment.startswith("dot-"):
        segment = "." + segment[len("dot-") :]
    return render_text(segment, tokens)


def iter_template_files(root: Path) -> Iterator[Path]:
    for path in sorted(root.rglob("*")):
        if any(part in _SKIP_NAMES for part in path.relative_to(root).parts):
            continue
        if path.is_file() and not path.name.endswith(".pyc"):
            yield path


def scaffold(customer: str, dest: Path, *, package: str | None = None, force: bool = False) -> tuple[Names, list[Path]]:
    """Create a new customer repo at ``dest``. Returns names and written files."""
    names = Names.from_customer(customer, package)
    dest = Path(dest)
    if dest.exists() and not dest.is_dir():
        raise ScaffoldError(f"{dest} exists and is a file.", "Choose another folder with --dir.")
    if dest.exists() and any(dest.iterdir()) and not force:
        raise ScaffoldError(
            f"{dest} already exists and is not empty.",
            "Choose another folder with --dir, or pass --force to write into it.",
        )
    tokens = names.tokens()
    root = template_root()
    if not root.is_dir():
        raise ScaffoldError(
            f"Template directory missing: {root}",
            "Reinstall fde-kit: `pip install --force-reinstall fde-kit`.",
        )

    # Render into a temporary sibling folder first, then move it into place, so a failure
    # half-way never leaves a half-written repo behind.
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{dest.name}-", dir=dest.parent))
    try:
        rendered = _render_tree(root, staging, tokens)
        written = []
        for out in rendered:
            final = dest / out.relative_to(staging)
            final.parent.mkdir(parents=True, exist_ok=True)
            os.replace(out, final)
            written.append(final)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return names, written


def _render_tree(root: Path, dest: Path, tokens: dict[str, str]) -> list[Path]:
    written: list[Path] = []
    for src in iter_template_files(root):
        rel = src.relative_to(root)
        out = dest.joinpath(*(_render_segment(p, tokens) for p in rel.parts))
        out.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix.lower() in _BINARY_SUFFIXES:
            shutil.copyfile(src, out)
        else:
            try:
                text = src.read_text(encoding="utf-8")
            except UnicodeDecodeError:  # not text: copy the bytes unchanged
                shutil.copyfile(src, out)
            else:
                out.write_text(render_text(text, tokens), encoding="utf-8", newline="\n")
        written.append(out)
    return written
