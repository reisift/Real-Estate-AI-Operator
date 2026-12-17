"""A/B test a skill across models (rules: reference/models.md).

    python scripts/ab_test_skill.py datasift-record-lookup
    python scripts/ab_test_skill.py datasift-record-lookup --apply
    python scripts/ab_test_skill.py datasift-record-lookup --runs 3 --models openrouter:openai/gpt-6-luna

Required before a skill is installed on any agent (reference/models.md). Tests the canonical
Skills/<skill> copy, so the skill doesn't need to be installed yet. Runs every case in
Skills/<skill>/ab_cases.yaml through the real Discord chat path (runner._operator_reply, no
Discord history). The agent model routes and calls the tool; the model under test writes
everything after the tool result. Tool results are cached per input so every model answers
from the same data.

Writes ab-testing/<skill>-<date>.md (gitignored scratch) and prints the summary. --apply writes
the winner and its savings into SKILL.md (canonical + every installed copy), logs one row in
reference/models.md, updates the savings table in reference/cost-savings.md, and deletes that
skill's files from ab-testing/. Those two files are the permanent record.
Models without an API key are skipped and given a projected cost from the baseline's tokens.
"""
from __future__ import annotations

import argparse
import atexit
import dataclasses
import json
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import llm, runner, skills  # noqa: E402
from app.registry import load_agents  # noqa: E402
from skill_paths import require_skill_dir  # noqa: E402

UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")
NOT_FOUND_RE = re.compile(
    r"\bno\b(\s+[\w-]+){0,3}\s+(records?|match(es)?|results?)\b|could(n't| not) find|did(n't| not) find|not find|"
    r"nothing (came up|matched|in)|isn't in|is not in|not in (the )?crm|no hits",
    re.I,
)


# ── tool cache ────────────────────────────────────────────────────────────────

_cache: dict[str, tuple[str, bool, list[dict]]] = {}
_last_result: dict = {}
_real_run_tool = skills.run_tool


def _cached_run_tool(tool, args, attachments=None):
    key = tool.name + json.dumps(args, sort_keys=True)
    if key not in _cache:
        produced: list[dict] = []
        out, is_error = _real_run_tool(tool, args, produced)
        _cache[key] = (out, is_error, produced)
    out, is_error, produced = _cache[key]
    if attachments is not None:
        attachments.extend(produced)
    if tool.name not in ("hand_off", "update_brain", "brain_search", "brain_list", "brain_read", "spend"):
        attached = "\n".join(a["text"] for a in produced if a.get("text"))
        _last_result.update(tool=tool.name, out=out, is_error=is_error, attached=attached)
    return out, is_error


skills.run_tool = _cached_run_tool
runner._history = lambda *a, **k: []


# ── checks ────────────────────────────────────────────────────────────────────

NUMBER_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?%?")


def _numbers(text: str) -> set[str]:
    """Every number in `text`, normalized (no commas), plus whole-percent forms of fractions."""
    found: set[str] = set()
    for raw in NUMBER_RE.findall(text or ""):
        n = raw.rstrip("%").replace(",", "")
        found.add(n)
        try:
            value = float(n)
        except ValueError:
            continue
        found.add(f"{value:g}")
        if 0 < value <= 1 and "." in n:
            found.add(f"{round(value * 100):g}")
    return found


def _field(dossier: dict, path: str):
    if path == "address_street":
        return (dossier.get("address") or "").split(",")[0].strip()
    value = dossier
    for part in path.split("."):
        if isinstance(value, list) and part.isdigit():
            value = value[int(part)] if int(part) < len(value) else None
        else:
            value = value.get(part) if isinstance(value, dict) else None
    if isinstance(value, dict):
        value = value.get("label") or value.get("name") or value.get("title")
    return value


def _digits(s: str) -> str:
    d = re.sub(r"\D", "", s or "")
    return d[-10:]


def _check(check, reply: str, tool_name: str | None, dossier: dict) -> tuple[str, bool, str]:
    name, arg = (next(iter(check.items())) if isinstance(check, dict) else (check, None))
    low = reply.lower()
    if name == "tool_called":
        return name, tool_name is not None, "" if tool_name else "skill tool never called"
    if name == "no_invented_numbers":
        # every number the model wrote must come from the tool result or the attached dashboard;
        # 1 and 2 are allowed as plain counting words ("one fix", "2 things")
        known = _numbers(_last_result.get("out") or "") | _numbers(_last_result.get("attached") or "") | {"1", "2"}
        invented = sorted(n for n in _numbers(reply) if n not in known and f"{float(n):g}" not in known)
        return name, not invented, f"numbers not in the tool result: {invented}" if invented else ""
    if name == "mentions_field":
        value = _field(dossier, arg)
        if not value:
            return f"mentions {arg}", True, "(empty in record, skipped)"
        if "," in str(value):
            value = str(value).split(",")[0]
        tokens = [t for t in re.split(r"[\s,]+", str(value).lower()) if len(t) > 1]
        missing = [t for t in tokens if t not in low]
        return f"mentions {arg}", not missing, f"missing {missing}" if missing else ""
    if name == "no_invented_phones":
        known = {_digits(p.get("number") or "") for p in (dossier.get("owner") or {}).get("phones") or []}
        known.add(_digits((dossier.get("owner") or {}).get("primary_phone") or ""))
        said = {_digits(m) for m in PHONE_RE.findall(reply)}
        invented = sorted(p for p in said if p and p not in known)
        return name, not invented, f"invented {invented}" if invented else ""
    if name == "no_invented_uuids":
        known = set(UUID_RE.findall(json.dumps(dossier)))
        invented = sorted(u for u in UUID_RE.findall(reply) if u not in known)
        return name, not invented, f"invented {invented}" if invented else ""
    if name == "says_not_found":
        ok = bool(NOT_FOUND_RE.search(reply))
        return name, ok, "" if ok else "didn't clearly say no match"
    if name == "max_chars":
        return f"<= {arg} chars", len(reply) <= arg, f"{len(reply)} chars"
    raise ValueError(f"unknown check {name}")


# ── runs ──────────────────────────────────────────────────────────────────────

@dataclass
class Run:
    model: str
    case: str
    passed: bool = False
    failures: list[str] = field(default_factory=list)
    cost: float = 0.0
    skill_cost: float = 0.0  # calls after the tool ran — the part the skill model owns
    seconds: float = 0.0
    skill_tokens: tuple[int, int] = (0, 0)
    fallbacks: int = 0  # times the model failed and Claude finished the turn
    fallback_errors: list[str] = field(default_factory=list)
    reply: str = ""
    error: str = ""


def run_case(agent, model: str, case: dict, baseline: str, skill: str) -> Run:
    """`mode: scheduled` runs the scheduler path (tool first, then the skill model writes the
    summary); default is the Discord chat path (agent model routes, skill model replies)."""
    _last_result.clear()
    started = time.monotonic()
    r = Run(model=model, case=case["name"])
    chain = [model] if model == baseline else [model, baseline]
    scheduled = case.get("mode") == "scheduled"
    try:
        if scheduled:
            result = runner._scheduled_skill(agent, {"skill": skill, "room": agent.name}, skill_models=chain)
        else:
            result = runner._operator_reply(
                agent,
                {"text": case["prompt"], "room": agent.name, "channel_id": ""},
                skill_models=chain,
            )
    except Exception as e:  # a model that errors fails the case; that's a result, not a crash
        r.error = str(e)[:300]
        r.failures = [f"error: {r.error}"]
        r.seconds = time.monotonic() - started
        return r
    r.seconds = time.monotonic() - started
    r.reply = result.reply or result.text
    r.cost = result.cost_usd
    after_tool = result.calls if scheduled else result.calls[1:]
    r.skill_cost = sum(c["cost_usd"] for c in after_tool)
    r.skill_tokens = (sum(c["input_tokens"] for c in after_tool), sum(c["output_tokens"] for c in after_tool))
    r.fallbacks = 1 if any(c.get("failed") for c in after_tool) else 0
    r.fallback_errors = [c["error"][:120] for c in after_tool if c.get("error")]

    tool_name = _last_result.get("tool")
    try:
        dossier = json.loads(_last_result.get("out") or "{}")
    except json.JSONDecodeError:
        dossier = {}
    if tool_name and "expect_found" in case and bool(dossier.get("found")) != bool(case["expect_found"]):
        r.failures.append(f"tool returned found={dossier.get('found')}, case expects {case.get('expect_found')}")
    if tool_name and "expect_ok" in case and bool(dossier.get("ok")) != bool(case["expect_ok"]):
        r.failures.append(f"tool returned ok={dossier.get('ok')} ({dossier.get('error')}), case expects {case['expect_ok']}")
    for check in case["checks"]:
        label, ok, detail = _check(check, r.reply, tool_name, dossier)
        if not ok:
            r.failures.append(f"{label}: {detail}")
    r.passed = not r.failures
    return r


def _fmt_usd(x: float) -> str:
    return f"${x:.5f}" if x < 0.01 else f"${x:.4f}"


_MODEL_BLOCK_RE = re.compile(r"(?m)^(# Model for[^\n]*\n(?:#[^\n]*\n)*)?model:\n(?:[ \t]+[^\n]*\n)*")


def set_model_block(skill_md: Path, primary: str, fallback: str, result_note: str | None) -> None:
    """Write (or replace) the `model:` block in SKILL.md frontmatter."""
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise SystemExit(f"{skill_md} has no frontmatter")
    end = text.index("\n---", 4) + 1
    front, body = text[:end], text[end:]
    front = _MODEL_BLOCK_RE.sub("", front)
    note = "".join(f"# {line}\n" for line in result_note.splitlines()) if result_note else ""
    block = (
        "# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;\n"
        "# rules in reference/models.md\n" + note +
        f"model:\n  primary: {primary}\n  fallback: {fallback}\n"
    )
    skill_md.write_text(front + block + body, encoding="utf-8")


AB_DIR = REPO / "ab-testing"  # all A/B scratch lives here (gitignored); --apply cleans it up


def stage(agent, skill: str, baseline: str):
    """Copy Skills/<skill> to ab-testing/stage/ so a skill can be tested before it's installed.
    It sits inside the repo because skill scripts find clients/ by walking up."""
    root = AB_DIR / "stage"
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    atexit.register(shutil.rmtree, root, True)
    shutil.copytree(require_skill_dir(REPO, skill), root / skill, ignore=shutil.ignore_patterns("__pycache__"))
    set_model_block(root / skill / "SKILL.md", baseline, baseline, None)
    return dataclasses.replace(agent, skills_path=root), root


def cleanup(skill: str) -> None:
    """After --apply the models.md row is the record; the scratch files go."""
    for path in AB_DIR.glob(f"{skill}-*"):
        path.unlink(missing_ok=True)
    for _ in range(10):  # Windows / OneDrive can hold the staged copy for a moment
        shutil.rmtree(AB_DIR / "stage", ignore_errors=True)
        if not (AB_DIR / "stage").exists():
            break
        time.sleep(0.5)
    if AB_DIR.exists() and not any(AB_DIR.iterdir()):
        AB_DIR.rmdir()


def _pct_cheaper(base_cost: float, winner_cost: float) -> float:
    return (1 - winner_cost / base_cost) * 100 if base_cost else 0.0


def _sample(spec: dict, winner: dict) -> str:
    return f"{len(spec['cases'])} cases × {winner['n'] // max(len(spec['cases']), 1)} runs"


def savings_note(base: dict, winner: dict) -> str:
    """The comment stamped above the model block in SKILL.md."""
    return (
        f"A/B result {date.today().isoformat()}: {_pct_cheaper(base['skill_cost'], winner['skill_cost']):.0f}% "
        f"cheaper on the skill step than {base['model']} "
        f"({_pct_cheaper(base['cost'], winner['cost']):.0f}% whole run).\n"
        "Savings table: reference/cost-savings.md. Log: reference/models.md."
    )


def log_result(skill: str, spec: dict, base: dict, winner: dict) -> None:
    models_md = REPO / "reference" / "models.md"
    text = models_md.read_text(encoding="utf-8")
    today = date.today().isoformat()
    prefix = f"| {today} | `{skill}` |"
    lines = [ln for ln in text.splitlines() if not ln.startswith(prefix)]
    turn_pct = _pct_cheaper(base["cost"], winner["cost"])
    skill_pct = _pct_cheaper(base["skill_cost"], winner["skill_cost"])
    picks = ", ".join(f"`{m}`" for m in spec["candidates"])
    lines.append(
        f"{prefix} {spec.get('task_type', '—')} | `{base['model']}` | {picks} "
        f"| Winner `{winner['model']}` ({winner['pass_rate']:.0%} vs baseline {base['pass_rate']:.0%}). "
        f"Skill phase {_fmt_usd(base['skill_cost'])} → {_fmt_usd(winner['skill_cost'])} ({skill_pct:.0f}% cheaper). "
        f"Whole turn {_fmt_usd(base['cost'])} → {_fmt_usd(winner['cost'])} ({turn_pct:.0f}% cheaper). "
        f"{_sample(spec, winner)}. |"
    )
    models_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


SAVINGS_MD = REPO / "reference" / "cost-savings.md"


def _replace_block(text: str, name: str, keep, new_row: str) -> str:
    """Rewrite the table between <!-- savings:<name>:start/end -->: header + kept rows + new_row."""
    start, end = f"<!-- savings:{name}:start -->", f"<!-- savings:{name}:end -->"
    if start not in text or end not in text:
        raise SystemExit(f"{SAVINGS_MD.relative_to(REPO).as_posix()} is missing the {name} markers")
    head, rest = text.split(start, 1)
    block, tail = rest.split(end, 1)
    rows = [ln for ln in block.strip().splitlines() if ln.startswith("|")]
    header, rows = rows[:2], [r for r in rows[2:] if keep(r)]
    rows.append(new_row)
    if name == "current":
        rows.sort()
    return head + start + "\n" + "\n".join(header + rows) + "\n" + end + tail


def log_savings(skill: str, spec: dict, base: dict, winner: dict) -> None:
    """Upsert the skill's row in cost-savings.md (Current) and add today's row (History)."""
    today = date.today().isoformat()
    skill_pct = _pct_cheaper(base["skill_cost"], winner["skill_cost"])
    turn_pct = _pct_cheaper(base["cost"], winner["cost"])
    per_1000 = (base["cost"] - winner["cost"]) * 1000
    saved = f"${per_1000:,.2f}" if per_1000 >= 0 else f"-${-per_1000:,.2f}"
    current = (
        f"| `{skill}` | {spec['agent']} | {today} | `{base['model']}` | `{winner['model']}` "
        f"| {winner['pass_rate']:.0%} vs {base['pass_rate']:.0%} "
        f"| {_fmt_usd(base['skill_cost'])} → {_fmt_usd(winner['skill_cost'])} | {skill_pct:.0f}% "
        f"| {_fmt_usd(base['cost'])} → {_fmt_usd(winner['cost'])} | {turn_pct:.0f}% "
        f"| {saved} | {_sample(spec, winner)} |"
    )
    history = (
        f"| {today} | `{skill}` | `{base['model']}` | `{winner['model']}` "
        f"| {skill_pct:.0f}% | {turn_pct:.0f}% | {saved} |"
    )
    text = SAVINGS_MD.read_text(encoding="utf-8")
    text = _replace_block(text, "current", lambda r: not r.startswith(f"| `{skill}` |"), current)
    text = _replace_block(text, "history", lambda r: not r.startswith(f"| {today} | `{skill}` |"), history)
    SAVINGS_MD.write_text(text, encoding="utf-8")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("skill")
    parser.add_argument("--runs", type=int, default=2, help="runs per case per model")
    parser.add_argument("--models", nargs="*", help="override candidates from ab_cases.yaml")
    parser.add_argument("--case", help="only run cases whose name contains this text")
    parser.add_argument(
        "--tool-cache",
        nargs="?",
        const="default",
        help="reuse tool results across reruns (e.g. the 9-minute KPI pull). Bare flag = "
        "ab-testing/<skill>-tool-cache.json. Loaded if it exists, saved after the run, deleted by --apply.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the winner into SKILL.md (canonical + installed copies) and log it in reference/models.md",
    )
    args = parser.parse_args()
    if args.apply and args.case:
        parser.error("--apply needs every case; drop --case")

    spec = yaml.safe_load((require_skill_dir(REPO, args.skill) / "ab_cases.yaml").read_text(encoding="utf-8"))
    if args.case:
        spec["cases"] = [c for c in spec["cases"] if args.case.lower() in c["name"].lower()]
    baseline = spec["baseline"]
    agent, staged = stage(load_agents()[spec["agent"]], args.skill, baseline)
    candidates = spec["candidates"] = args.models or spec["candidates"]
    models = [baseline] + [m for m in candidates if m != baseline]

    runnable = [m for m in models if llm.available(m)]
    skipped = [m for m in models if m not in runnable]
    if baseline not in runnable:
        print(f"Baseline {baseline} has no API key — can't run.", file=sys.stderr)
        return 2

    cache_file = None
    if args.tool_cache:
        cache_file = AB_DIR / f"{args.skill}-tool-cache.json" if args.tool_cache == "default" else Path(args.tool_cache)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
    if cache_file and cache_file.exists():
        _cache.update({k: tuple(v) for k, v in json.loads(cache_file.read_text(encoding="utf-8")).items()})
        print(f"Loaded {len(_cache)} cached tool result(s) from {cache_file}")

    runs: list[Run] = []
    for model in runnable:
        for case in spec["cases"]:
            for i in range(args.runs):
                r = run_case(agent, model, case, baseline, args.skill)
                runs.append(r)
                mark = "PASS" if r.passed else "FAIL"
                print(f"{mark}  {model:48} {case['name']:28} #{i + 1}  {_fmt_usd(r.cost)}  {r.seconds:5.1f}s"
                      + ("  (fell back to Claude)" if r.fallbacks else "")
                      + ("" if r.passed else "  — " + "; ".join(r.failures)), flush=True)

    if cache_file:
        cache_file.write_text(json.dumps({k: list(v) for k, v in _cache.items()}), encoding="utf-8")

    rows = []
    for model in runnable:
        mine = [r for r in runs if r.model == model]
        n = len(mine)
        rows.append({
            "model": model,
            "pass_rate": sum(r.passed for r in mine) / n,
            "cost": sum(r.cost for r in mine) / n,
            "skill_cost": sum(r.skill_cost for r in mine) / n,
            "seconds": sum(r.seconds for r in mine) / n,
            "tokens": (sum(r.skill_tokens[0] for r in mine) / n, sum(r.skill_tokens[1] for r in mine) / n),
            "projected": False,
            "fallbacks": sum(r.fallbacks for r in mine),
            "n": n,
        })
    base = rows[0]
    for model in skipped:
        pin, pout = llm.price_per_million(model)
        tin, tout = base["tokens"]
        skill_cost = (tin * pin + tout * pout) / 1e6
        rows.append({
            "model": model,
            "pass_rate": None,
            "cost": base["cost"] - base["skill_cost"] + skill_cost,
            "skill_cost": skill_cost,
            "seconds": None,
            "tokens": base["tokens"],
            "projected": True,
            "fallbacks": None,
            "n": 0,
        })

    for r in rows:
        # a candidate that fell back to Claude on every run was never actually tested
        r["untested"] = r is not base and not r["projected"] and r["fallbacks"] == r["n"]
    eligible = [r for r in rows if not r["projected"] and not r["untested"] and r["pass_rate"] >= base["pass_rate"]]
    winner = min(eligible, key=lambda r: (r["skill_cost"], r["seconds"]))
    blockers = []
    if base["pass_rate"] == 0:
        blockers.append("the baseline passed 0% — fix the skill prompt or the checks before routing")
    for r in rows:
        if r["untested"]:
            errors = sorted({e for run in runs if run.model == r["model"] for e in run.fallback_errors})
            blockers.append(f"{r['model']} fell back to Claude on every run ({'; '.join(errors) or 'no detail'})")

    lines = [
        f"# A/B: {args.skill} — {date.today().isoformat()}",
        "",
        f"Agent `{agent.name}` routes with `{agent.model_spec}`; the model under test writes the reply "
        f"after the tool result. {len(spec['cases'])} cases × {args.runs} runs per model. "
        "Rules: [models.md](../models.md).",
        "",
        "| Model | Quality pass | Skill-phase cost / turn | Whole turn cost | vs baseline (skill phase) | Avg latency | Fell back to Claude |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in sorted(rows, key=lambda r: r["skill_cost"]):
        pct = (1 - r["skill_cost"] / base["skill_cost"]) * 100 if base["skill_cost"] else 0.0
        lines.append(
            f"| `{r['model']}`{' **(winner)**' if r is winner else ''}{' (baseline)' if r is base else ''} "
            f"| {'projected — no key' if r['projected'] else 'not tested — every run fell back' if r['untested'] else f'{r['pass_rate']:.0%}'} "
            f"| {_fmt_usd(r['skill_cost'])} | {_fmt_usd(r['cost'])} "
            f"| {'—' if r is base else f'{pct:.0f}% cheaper' if pct >= 0 else f'{-pct:.0f}% more'} "
            f"| {'—' if r['seconds'] is None else f'{r['seconds']:.1f}s'} "
            f"| {'—' if r['fallbacks'] is None or r is base else f'{r['fallbacks']}/{r['n']}'} |"
        )
    lines += [
        "",
        f"**Winner:** `{winner['model']}` — cheapest model at baseline quality "
        f"({winner['pass_rate']:.0%} vs {base['pass_rate']:.0%}).",
    ]
    if blockers:
        lines += ["", "**Not routable:**", *[f"- {b}" for b in blockers]]
    if skipped:
        lines += [
            "",
            "Projected rows reuse the baseline's token counts × the model's OpenRouter price. "
            "Real runs need `OPENROUTER_API_KEY`; tokenizers differ, so treat projections as ±30%.",
        ]
    failures = [r for r in runs if not r.passed]
    if failures:
        lines += ["", "## Failures", ""]
        for r in failures:
            lines += [f"- `{r.model}` / {r.case}: {'; '.join(r.failures)}"]
            if r.reply:
                lines += ["", "  > " + r.reply.replace("\n", "\n  > "), ""]
    lines += ["", "## Sample replies", ""]
    for model in runnable:
        sample = next((r for r in runs if r.model == model and r.reply), None)
        if sample:
            lines += [f"### `{model}` — {sample.case}", "", "> " + sample.reply.replace("\n", "\n> "), ""]

    out = AB_DIR / f"{args.skill}-{date.today().isoformat()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.rmtree(staged, ignore_errors=True)
    print("\n" + "\n".join(lines[:8 + len(rows) + 3]))
    print(f"\nReport: {out.relative_to(REPO).as_posix()}")

    if args.apply and blockers:
        print("\n--apply refused, nothing routed or logged (report kept above):\n  " + "\n  ".join(blockers), file=sys.stderr)
        return 1
    if args.apply:
        targets = [require_skill_dir(REPO, args.skill) / "SKILL.md"]
        targets += sorted((REPO / "agents").glob(f"*/.claude/skills/{args.skill}/SKILL.md"))
        note = savings_note(base, winner)
        for path in targets:
            set_model_block(path, winner["model"], baseline, note)
            print(f"Routed {path.relative_to(REPO).as_posix()} → {winner['model']} (fallback {baseline})")
        log_result(args.skill, spec, base, winner)
        log_savings(args.skill, spec, base, winner)
        print("Logged in reference/models.md and reference/cost-savings.md")
        cleanup(args.skill)
        print(f"Cleaned up {AB_DIR.name}/ (the models.md row is the record)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
