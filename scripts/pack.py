"""Zip a shareable copy of the team: no secrets, no scratch, Fly app name swapped.

    python scripts/pack.py                 # -> ../real-estate-ai-operator-agent-team.zip
    python scripts/pack.py --out team.zip

Works on Mac and Windows. Recipients normally clone the GitHub repo instead; this is for sending
a zip. Inside a git checkout, the file list is whatever git would commit (.gitignore keeps out
.env, ab-testing/, venvs, caches). Outside one, the same exclusions are applied by hand.
"""
from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from skill_paths import find_skill_dir  # noqa: E402

FLY_APP = "re-ai-operator-bootcamp"  # the original builder's app; Fly names are global
PLACEHOLDER = "your-app-name"
SWAP_SUFFIXES = {".md", ".mdc", ".toml", ".sh"}

EXCLUDE_DIRS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "ab-testing", "internal", "datasift-team",
}
EXCLUDE_FILES = [".env", ".env.*", "*.env", "*.pyc", "*.log", ".DS_Store"]
KEEP_FILES = {".env.example"}


def _excluded(rel: Path) -> bool:
    if any(part in EXCLUDE_DIRS for part in rel.parts[:-1]):
        return True
    name = rel.name
    return name not in KEEP_FILES and any(fnmatch.fnmatch(name, pat) for pat in EXCLUDE_FILES)


def list_files() -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=REPO, capture_output=True, check=True,
        ).stdout.decode("utf-8")
        files = [Path(p) for p in out.split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        files = [p.relative_to(REPO) for p in REPO.rglob("*") if p.is_file()]
    return sorted(f for f in files if (REPO / f).is_file() and not _excluded(f))


def installed_skill_sources() -> dict[Path, Path]:
    """agents/<a>/.claude/skills/<s>/<file> → Skills/<s>/<file>, so the zip ships the canonical copy."""
    mapping = {}
    for installed in (REPO / "agents").glob("*/.claude/skills/*"):
        if not installed.is_dir():
            continue
        canonical = find_skill_dir(REPO, installed.name)
        if canonical is None:
            continue
        for src in canonical.rglob("*"):
            if src.is_file() and not _excluded(src.relative_to(REPO)):
                mapping[installed.relative_to(REPO) / src.relative_to(canonical)] = src
    return mapping


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO.parent / f"{REPO.name}.zip")
    args = parser.parse_args()

    skill_copies = installed_skill_sources()
    installed_roots = {Path(*p.parts[:5]) for p in skill_copies}  # agents/<a>/.claude/skills/<s>
    files = [f for f in list_files() if not any(root in f.parents for root in installed_roots)]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    swapped = 0
    with zipfile.ZipFile(args.out, "w", zipfile.ZIP_DEFLATED) as zf:
        entries = {f: REPO / f for f in files} | {dest: src for dest, src in skill_copies.items()}
        for rel, src in sorted(entries.items()):
            arcname = (Path(REPO.name) / rel).as_posix()
            if src.suffix in SWAP_SUFFIXES:
                text = src.read_text(encoding="utf-8")
                if FLY_APP in text:
                    text = text.replace(FLY_APP, PLACEHOLDER)
                    swapped += 1
                zf.writestr(arcname, text)
            else:
                zf.write(src, arcname)

    print(f"Packed {len(entries)} files -> {args.out}")
    print(f"Swapped the Fly app name for '{PLACEHOLDER}' in {swapped} file(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
