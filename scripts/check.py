"""Project health check: the mistakes that break the team without a Python error.

    python scripts/check.py

Run by .github/workflows/ci.yml on every push and pull request, before anything deploys.
Needs no API keys. Exits 1 and lists every problem it finds.
"""
from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from skill_paths import find_skill_dir, iter_skill_dirs  # noqa: E402

APP_MODULES = [
    "app.config", "app.registry", "app.bus", "app.state", "app.llm", "app.privacy", "app.brain",
    "app.learning", "app.lesson_access", "app.lesson_chat", "app.skills", "app.runner", "app.asks",
    "app.scheduler", "app.dispatcher", "app.hello", "app.spend", "app.main", "app.channels", "app.chat", "app.inbox",
    "app.gateway", "app.discord_api", "app.discord_gateway", "app.slack_api", "app.slack_gateway", "app.lookups", "app.late_limits", "app.delegable",
    "app.supervisor", "app.discord_audio", "app.listening", "app.rooms", "app.conversation", "app.work", "app.jobs",
    "app.objectives", "app.datasets", "app.calculations", "app.quotes", "app.outcomes", "app.evidence",
    "app.origin", "app.intent",
]
_DAYS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# Discord voice is an optional add-on (requirements-voice.txt). A text-only computer can't load these,
# so main() says they weren't checked. GitHub installs the add-on and always checks them.
VOICE_ONLY = {"app.discord_audio", "app.listening", "test_discord_flow.DiscordFlow", "test_listening"}

problems: list[str] = []


def voice_missing() -> str:
    """Why the voice code can't be checked here, or ""."""
    from app import packages

    return packages.voice_problem()


def problem(msg: str) -> None:
    problems.append(msg)


def check_imports() -> None:
    skip = VOICE_ONLY if voice_missing() else set()
    for name in APP_MODULES:
        if name in skip:
            continue
        try:
            importlib.import_module(name)
        except Exception as e:  # noqa: BLE001 - any import failure is the finding
            problem(f"{name} doesn't import: {type(e).__name__}: {e}")


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
        for p in folder.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }


def check_skills(agents: dict) -> None:
    from ab_test_skill import BASELINE, validate
    from install_skill import routing_problems
    from app import config, skills

    if BASELINE != "anthropic:claude-sonnet-5-5" or config.model_spec() != BASELINE:
        problem("The application default and skill benchmark must be direct Sonnet 5.5")
    for name in skills._ADAPTERS:
        for error in routing_problems(name):
            problem(f"{name}: {error}")
        canonical = find_skill_dir(REPO, name)
        if canonical and (canonical / "ab_cases.yaml").is_file():
            try:
                spec = yaml.safe_load((canonical / "ab_cases.yaml").read_text(encoding="utf-8"))
                validate(spec)
            except (ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
                problem(f"{name}: invalid benchmark ({exc})")
    for agent in agents.values():
        if agent.model != config.AGENT_MODEL or agent.model_spec != BASELINE:
            problem(f"agents/{agent.name}/agent.yaml: model must be {config.AGENT_MODEL}")
        for skill in agent.installed_skills():
            where = f"agents/{agent.name}/.claude/skills/{skill}"
            canonical = find_skill_dir(REPO, skill)
            if canonical is None:
                problem(f"{where} has no canonical copy in Skills/.../{skill}")
            elif _files(canonical) != _files(agent.skills_dir / skill):
                problem(
                    f"{where} doesn't match {canonical.relative_to(REPO).as_posix()}. "
                    f"Run: python scripts/install_skill.py {skill} {agent.name}"
                )
            try:
                front = skills.skill_frontmatter(agent, skill)
            except yaml.YAMLError as e:
                problem(f"{where}/SKILL.md frontmatter isn't valid YAML (quote values containing ': '): {e}")
                continue
            route = front.get("model") or {}
            if not route.get("primary"):
                problem(f"{where} has no model.primary, so it's switched off. Run: python scripts/ab_test_skill.py {skill} --apply")
            elif (route.get("fallback") != BASELINE or skills.skill_models(agent, skill)[-1] != BASELINE
                  or config.model_spec(route["primary"]) != route["primary"]):
                problem(f"{where}: invalid skill route or fallback (must resolve to {BASELINE})")
            if skill not in skills._ADAPTERS:
                problem(f"{where} has no tool adapter in app/skills.py _ADAPTERS (guides/HOW_TO_CREATE_A_SKILL.md step 4)")


def check_skill_scripts() -> None:
    """Every skill script must import the way the gateway loads it, not only via `python script.py`."""
    from app import skills

    stems: dict[str, str] = {}
    clients = {p.stem for p in (REPO / "clients").glob("*.py")}
    for skill_dir in iter_skill_dirs(REPO):
        for script in sorted((skill_dir / "scripts").rglob("*.py")):
            rel = script.relative_to(REPO).as_posix()
            if script.stem in sys.stdlib_module_names or script.stem in clients:
                problem(f"{rel} is named {script.stem}.py, which hides a library the skill would import")
            prior = stems.get(script.stem)
            if prior:
                problem(f"{rel} uses the module name {script.stem}, already used by {prior}")
            else:
                stems[script.stem] = rel
        for failure in skills.import_scripts(skill_dir / "scripts"):
            problem(f"{skill_dir.relative_to(REPO).as_posix()}: {failure}")
    lookup_dir = find_skill_dir(REPO, "datasift-record-lookup")
    lookup = (lookup_dir / "scripts" / "lookup.py").resolve() if lookup_dir else None
    loaded = skills._modules.get(lookup) if lookup else None
    if loaded is not None and not hasattr(loaded, "build_dossier"):
        problem("Skills/.../datasift-record-lookup/scripts/lookup.py loaded but has no build_dossier")
    if loaded is not None and lookup is not None:
        import insights

        got = Path(getattr(insights, "__file__", "")).resolve()
        expect = lookup.parent / "insights.py"
        if got != expect:
            problem(f"datasift-record-lookup imported insights from {got}, expected {expect}")


def check_schedules(agents: dict) -> None:
    for agent in agents.values():
        installed = set(agent.installed_skills())
        for i, s in enumerate(agent.schedules):
            where = f"agents/{agent.name}/agent.yaml schedules[{i}]"
            if s.get("skill") not in installed:
                problem(f"{where}: skill '{s.get('skill')}' isn't installed on {agent.name}")
            if not _TIME.match(str(s.get("at", ""))):
                problem(f"{where}: at must be a quoted 24-hour time like \"08:54\", got {s.get('at')!r}")
            tz = s.get("timezone")
            if tz:
                try:
                    ZoneInfo(str(tz))
                except (ZoneInfoNotFoundError, ValueError):
                    problem(f"{where}: unknown timezone {tz!r} (use a name like America/Chicago)")
            days = s.get("days")
            if isinstance(days, list):
                bad = [d for d in days if str(d).lower()[:3] not in _DAYS]
                if bad:
                    problem(f"{where}: unknown days {bad} (use mon, tue, wed, thu, fri, sat, sun)")
        from app import scheduler

        for p in scheduler.problems(agent):
            problem(f"agents/{agent.name}/agent.yaml schedules: {p}")


def check_team(agents: dict) -> None:
    from app import hello, registry

    for agent in agents.values():
        if agent.cwd.name != agent.name:
            problem(f"agents/{agent.cwd.name}/agent.yaml says name: {agent.name}. The folder and the name must match")
        if agent.next_teammate and agent.next_teammate not in agents:
            problem(f"agents/{agent.name}/agent.yaml: next_teammate '{agent.next_teammate}' isn't an agent")
        if agent.practice not in registry.PRACTICES:
            problem(f"agents/{agent.name}/agent.yaml: practice '{agent.practice}' isn't known (use seller, or leave it out)")
    registry.forget()
    if agents and sorted(hello.order_for()) != sorted(agents):
        problem("app/hello.py: the introductions should include every agent once")
    seen: dict[str, str] = {}
    for agent in agents.values():
        for alias in sorted(registry.aliases(agent)):
            if seen.setdefault(alias, agent.name) != agent.name:
                problem(f"agents/{agent.name} and agents/{seen[alias]} both answer to '{alias}'. Give one another display_name")


def check_lanes(agents: dict) -> None:
    """On the installed team: every lane page and playbook exists, and whoever holds one of these
    skills carries the page that explains it."""
    from app import brain
    from app.registry import missing_playbooks

    for agent in agents.values():
        where = f"agents/{agent.name}/agent.yaml"
        for page in brain.missing_lane_pages(agent.brain):
            problem(f"{where}: brain page {page!r} does not exist")
        for book in missing_playbooks(agent):
            problem(f"{where}: playbook {book!r} is not in playbooks/")
        for skill, page in (("real-estate-comping", "datasift/methodology-comps"),
                            ("market-analysis", "datasift/methodology-market-analysis")):
            if agent.assigned(skill) and f"## {page}.md" not in brain.render_lane(agent.brain):
                problem(f"{where}: add {page} under brain:, since {agent.label} runs {skill}")


def check_channels(agents: dict) -> None:
    from app import channels

    try:
        yaml.safe_load(channels.CHANNELS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        problem("channels.yaml is missing (guides/HOW_TO_SET_UP_CHANNELS.md)")
        return
    except yaml.YAMLError as e:
        problem(f"channels.yaml isn't valid YAML: {e}")
        return
    data = channels.load()
    if not data["team"]["channels"]:
        problem("channels.yaml: team.channels is empty, so there's no main team chat")
    if data["team"]["lead"] not in agents:
        problem(f"channels.yaml: team.lead '{data['team']['lead']}' isn't an agent")
    owners: dict[str, str] = {c: "team" for c in data["team"]["channels"]}
    for name, members in data["shared"].items():
        if not members:
            problem(f"channels.yaml: shared channel '{name}' lists no agents")
        for m in members:
            if m not in agents:
                problem(f"channels.yaml: shared channel '{name}' lists '{m}', but there's no agents/{m}/agent.yaml")
        if name in owners:
            problem(f"channels.yaml: '{name}' is both a {owners[name]} channel and a shared channel")
        owners[name] = "shared"
    for agent in agents.values():
        own = channels.norm(agent.channel) or agent.name
        if own in owners:
            problem(f"agents/{agent.name}/agent.yaml: channel '{own}' is already a {owners[own]} channel in channels.yaml")
        owners[own] = f"{agent.name}'s own"


def check_routing() -> None:
    """Operator messages reach the agent they're meant for (app/hello.py, app/channels.py)."""
    from app.channels import Room, addressed, named_members
    from app.hello import is_hello_trigger, is_pitch_trigger
    from app import brain

    for text in ("Hello World", "good morning team!", "<@123> Good morning", "Meet the team",
                 "Can you introduce yourselves, please?"):
        if not is_hello_trigger(text):
            problem(f"app/hello.py: {text!r} should start the meet-the-team chain")
    for text in ("Good morning, pull 123 Main St", "good morning team, how did the dials go yesterday?",
                 "Hello world. Look up 42 Oak Ave for me"):
        if is_hello_trigger(text):
            problem(f"app/hello.py: {text!r} is a request, but it starts the meet-the-team chain and gets dropped")
    for text in ("How cool is DataSift", "why datasift", "tell me about datasift", "why sift is cool"):
        if not is_pitch_trigger(text):
            problem(f"app/hello.py: {text!r} should start the DataSift pitch chain")
    for text in ("How cool is DataSift and pull 123 Main", "tell me about datasift then look up an address"):
        if is_pitch_trigger(text):
            problem(f"app/hello.py: {text!r} is a request, but it starts the DataSift pitch chain")
    rendered = brain.render()
    if not rendered.startswith("## index.md"):
        problem("brain render should open with index.md, the map")
    for needle in (
        "## datasift/what-is-datasift.md",
        "## datasift/glossary.md",
        "## datasift/account-actions.md",
        "Pro Advanced Geography: neighborhood",
        "## datasift/features/index.md",
        "## anti-ai-style.md",
        "## soul.md",
        "CEO / Chief Product Officer",
        "[[datasift/methodology-comps]]",
        "[[datasift/case-studies/index]]",
    ):
        if needle not in rendered:
            problem(f"brain render is missing {needle}; every agent should get the core pages and the map")
    for shelf in ("## datasift/methodology-comps.md", "## datasift/bootcamp.md", "## datasift/why-its-cool.md",
                  "## interview.md", "## sales/index.md"):
        if shelf in rendered:
            problem(f"brain core carries {shelf}; lane and shelf pages open only for the agent or message that needs them")
    if len(rendered) > 45_000:
        problem(f"the core brain is {len(rendered):,} characters in every prompt; move pages to a lane or the shelf")
    if "type: help-article" in rendered:
        problem("a help article is in every prompt; library pages should open only when needed")
    from app.registry import load_agents as _load_agents
    from app.registry import missing_playbooks

    for _agent in _load_agents().values():
        for _page in brain.missing_lane_pages(_agent.brain):
            problem(f"agents/{_agent.name}/agent.yaml: brain page {_page!r} does not exist")
        for _book in missing_playbooks(_agent):
            problem(f"agents/{_agent.name}/agent.yaml: playbook {_book!r} is not in playbooks/")
    if "COPY playbooks/" not in (REPO / "Dockerfile").read_text(encoding="utf-8"):
        problem("Dockerfile must copy playbooks/; agents carry their playbooks in the prompt")
    if "## datasift/glossary.md" in brain.opened_note("what does the glossary say", skip=brain.loaded()):
        problem("a page already in the prompt should not be opened a second time")
    for question, page in (
        ("how do I swap an owner", "datasift/features/owners-and-phonebook/how-to-update-owner-information.md"),
        ("how to connect google calendar", "datasift/features/tasks-and-appointments/google-calendar-integration.md"),
        ("visual distress score", "datasift/features/ai-scores/visual-distress-score.md"),
    ):
        if page not in [hit["path"] for hit in brain.search(question)]:
            problem(f"brain_search for {question!r} should find {page}")
    for question, page in (
        ("Does viewing a record in SiftMap use property usage?", "datasift/features/credits-and-usage/index.md"),
        ("Which neighborhoods can I choose in Advanced Geography?", "datasift/features/siftmap/index.md"),
        ("What do I do after a rejected offer?", "datasift/acquisitions.md"),
        ("Why should I use DataSift?", "datasift/why-its-cool.md"),
        ("What makes DataSift better than a spreadsheet?", "datasift/why-its-cool.md"),
        ("Do you have any testimonials?", "datasift/case-studies/testimonials.md"),
        ("I have a full time job, can this work?", "datasift/case-studies/starting-out.md"),
    ):
        if page not in [rel for rel, _ in brain.open_for(question)]:
            problem(f"{question!r} should open {page}")
    if "google-calendar-integration.md" not in brain.opened_note("How do I connect google calendar?"):
        problem("a how-to question should open its help article, even in a room with no tools")
    sold_ask = "Go check Wake County sold properties and tell me the investor transactions"
    if "sold-properties-analyzing-transactions.md" not in brain.opened_note(sold_ask):
        problem("a sold-properties ask should open the Sold Properties help article")
    broken = brain.broken_links()
    for link in broken:
        problem(f"brain wikilink does not resolve: {link}")
    role_pages = "\n".join(body for _, body in brain.open_for("What's my role at DataSift?"))
    if "CEO / Chief Product Officer" not in role_pages:
        problem("asking for a role should open datasift/people.md, which has the title")
    feature_pages = [rel for rel, _ in brain.open_for("What features do you know about DataSift?")]
    if "datasift/what-is-datasift.md" not in feature_pages:
        problem("a feature question should open datasift/what-is-datasift.md")
    if brain.open_for("hey"):
        problem("a hello should not open a brain page")
    room = Room("team", "general", ("atlas", "diggs", "roma", "quinn"))
    for text, meant in (
        ("Quinn, what did Atlas say about the follow-up?", ["quinn"]),
        ("<@U123> Diggs, pull 123 Main St and send it to Roma", ["diggs"]),
        ("@diggs and @roma, what do you think?", ["diggs", "roma"]),
    ):
        got = named_members(room, text)
        if got != meant:
            problem(f"app/channels.py: {text!r} calls {got}, but it's meant for {meant}")
    for text in ("<#C123|roma> what's on the board today?", "what's on the board today?", "what did Atlas say?"):
        got = named_members(room, text)
        if got:
            problem(f"app/channels.py: {text!r} calls {got}, but nobody was addressed")
    if addressed(room, "what's on the board today?") != "atlas":
        problem("app/channels.py: a shared room with nobody named should still fall back to the lead")

def check_no_secrets_tracked() -> None:
    try:
        tracked = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return
    for path in tracked.splitlines():
        name = Path(path).name
        if name != ".env.example" and (name == ".env" or name.startswith(".env.") or name.endswith(".env")):
            problem(f"{path} is committed to git. Remove it (git rm --cached {path}) and rotate every key in it.")


def check_one_datasift_key() -> None:
    """DATASIFT_API_KEY is the only name for the Open API key. The old one is built from two pieces
    so this file doesn't flag itself."""
    old = "REISIFT" + "_API_KEY"
    try:
        found = subprocess.run(["git", "grep", "-l", "-i", "-F", old], cwd=REPO, capture_output=True, text=True)
    except OSError:
        return
    if found.returncode > 1:
        # Not a git checkout. check_no_secrets_tracked skips the same way.
        return
    for path in found.stdout.splitlines():
        problem(f"{path} uses {old}. The DataSift key is DATASIFT_API_KEY everywhere.")


def check_privacy() -> None:
    """Seller phone numbers reach a model only as their last four digits (app/privacy.py), and
    OpenRouter calls require ZDR routing and deny data collection (app/llm.py)."""
    from app import config, llm, skills

    dossier = {
        "owner": {
            "primary_phone": "8655550100",
            "phones": [{"number": "(865) 555-0101", "type": "mobile", "status": "CORRECT"}],
            "personal_representative_phone": 18655550102,
        },
        "messages": ["Call her at 865-555-0103 or +18655550104 after 5, or her son at 8655550107."],
        "record_id": 8655550105,
        "note": "Tasks due 125 · completed 340",
        "_attach_text": "Owner cell 865.555.0106",
    }
    tool = skills.Tool(name="privacy_check", skill="", schema={}, run=lambda args: dossier)
    attachments: list[dict] = []
    text, _ = skills.run_tool(tool, {}, attachments)
    shown = text + "".join(a.get("text", "") for a in attachments)
    for raw in ("8655550100", "(865) 555-0101", "18655550102", "865-555-0103", "+18655550104", "865.555.0106",
                "8655550107"):
        if raw in shown:
            problem(f"app/skills.py run_tool lets a full phone number through: {raw[:3]}... ending {raw[-4:]}")
    for kept in ("8655550105", "Tasks due 125 · completed 340"):
        if kept not in shown:
            problem(f"app/privacy.py masked something that isn't a phone number: {kept}")

    sent: dict = {}

    class _Sent(Exception):
        pass

    def fake_post(url, **kwargs):
        sent.update(kwargs.get("json") or {})
        raise _Sent

    real_post, real_key = llm.httpx.post, config.OPENROUTER_API_KEY
    llm.httpx.post, config.OPENROUTER_API_KEY = fake_post, "check"
    try:
        llm._openrouter(None, "check/model", "check", [{"role": "user", "content": "check"}], [], None, 10)
    except _Sent:
        pass
    finally:
        llm.httpx.post, config.OPENROUTER_API_KEY = real_post, real_key
    provider = sent.get("provider") or {}
    if (provider.get("data_collection") != "deny" or provider.get("zdr") is not True
            or provider.get("require_parameters") is not True):
        problem("app/llm.py: OpenRouter must require ZDR and parameter support and deny provider collection")


def check_spend() -> None:
    """A spend question is answered from the ledger, and a work request is left alone."""
    from datetime import datetime, timezone

    from app.spend import is_question, mentions, report, tool

    for text in (
        "how much have I spent",
        "how much have I spent on Atlas",
        "how much have I spent in Claude this month",
        "what's our llm spend",
        "@diggs how much has Roma cost",
    ):
        if not is_question(text):
            problem(f"app/spend.py: {text!r} should be answered from the ledger")
    for text in (
        "how much does 123 Main cost",
        "how much have I spent on the mailer for oak street",
        "how cool is datasift",
    ):
        if is_question(text):
            problem(f"app/spend.py: {text!r} is a request, but it gets the spend ledger instead")
    if not mentions("do you have cost tracking"):
        problem("app/spend.py: asking whether an agent tracks cost should open the ledger")
    if mentions("how much does 123 Main cost"):
        problem("app/spend.py: a property price question should not open the model ledger")
    from app.runner import _chat_system, _team_system
    from app.registry import load_agents

    roster = load_agents()
    ledger_tool = tool()
    for agent in roster.values():
        prompt = _chat_system(agent, {"room": agent.name, "room_kind": "agent"}, [ledger_tool], None)
        if "You do track it" not in prompt:
            problem(f"app/runner.py: {agent.name} is not told they can answer a spend question")
    anyone = next(iter(roster.values()))
    team_prompt = _team_system(anyone, {"room": "general", "present": sorted(roster), "turn": "answer"})
    if "Never say you don't have cost tracking" not in team_prompt:
        problem("app/runner.py: a team reply can still claim it has no cost tracking")
    now = datetime(2026, 12, 9, 18, tzinfo=timezone.utc)
    rows = [
        {
            "id": "team",
            "agent": "atlas",
            "cost_usd": 1.2,
            "finished_at": now,
            "calls": [
                {"model": "anthropic:claude-sonnet-4-6", "cost_usd": 1.0, "agent": "atlas"},
                {"model": "anthropic:claude-sonnet-4-6", "cost_usd": 0.2, "agent": "diggs"},
            ],
        },
        {
            "id": "old",
            "agent": "roma",
            "cost_usd": 0.5,
            "finished_at": datetime(2026, 11, 1, tzinfo=timezone.utc),
            "calls": [],
        },
    ]
    full = report(rows, "how much have I spent")
    if "Atlas — $1.00" not in full or "Diggs — $0.20" not in full or "Roma — $0.50" not in full:
        problem(f"app/spend.py: agent totals are wrong:\n{full}")
    if "anthropic:claude-sonnet-4-6 — $1.20" not in full or "Earlier tasks, model not recorded — $0.50" not in full:
        problem(f"app/spend.py: model totals are wrong:\n{full}")
    claude = report(rows, "how much have I spent in Claude")
    if "Roma" in claude or "$1.20" not in claude:
        problem(f"app/spend.py: a Claude question should skip Roma's untagged task:\n{claude}")
    atlas = report(rows, "how much have I spent on Atlas")
    if "Diggs" in atlas or "$1.00" not in atlas:
        problem(f"app/spend.py: an Atlas question should be Atlas only:\n{atlas}")
    month = report(rows, "how much have I spent this month", now=now)
    if "Roma" in month or "Atlas" not in month:
        problem(f"app/spend.py: this month should drop November and keep December:\n{month}")
    from app.spend import is_skill_cost

    for text in (
        "how much did that comps cost",
        "how much did that cost you to run that comps",
        "what did that rehab cost",
        "how much have I spent on comps",
    ):
        if not is_question(text) or not is_skill_cost(text):
            problem(f"app/spend.py: {text!r} should be that skill's cost")
    for text in (
        "how much does a rehab cost",
        "how much does 123 Main cost",
        "how much have I spent on the mailer for oak street",
    ):
        if is_question(text) or is_skill_cost(text):
            problem(f"app/spend.py: {text!r} is not a model-cost question")
    skill_rows = [
        {
            "id": "old-comps",
            "agent": "roma",
            "cost_usd": 0.04,
            "finished_at": datetime(2026, 12, 17, 16, tzinfo=timezone.utc),
            "skill": "real-estate-comping",
            "calls": [{"model": "anthropic:claude-sonnet-4-6", "cost_usd": 0.04, "skill": "real-estate-comping"}],
        },
        {
            "id": "new-comps",
            "agent": "roma",
            "cost_usd": 0.22,
            "finished_at": datetime(2026, 12, 17, 17, tzinfo=timezone.utc),
            "skill": "real-estate-comping",
            "calls": [{"model": "anthropic:claude-sonnet-4-6", "cost_usd": 0.22, "skill": "real-estate-comping"}],
        },
        {
            "id": "rehab",
            "agent": "roma",
            "cost_usd": 0.11,
            "finished_at": datetime(2026, 12, 17, 17, 30, tzinfo=timezone.utc),
            "skill": "rehab-estimator",
            "calls": [{"model": "anthropic:claude-sonnet-4-6", "cost_usd": 0.11, "skill": "rehab-estimator"}],
        },
    ]
    last = report(skill_rows, "how much did that comps cost", speaker="roma")
    if "0.22" not in last or "0.04" in last or "rehab" in last.lower():
        problem(f"app/spend.py: 'that comps' should be Roma's latest comps charge:\n{last}")
    total = report(skill_rows, "how much have I spent on comps", speaker="roma")
    if "0.26" not in total:
        problem(f"app/spend.py: comps total should add both Roma runs:\n{total}")
    mine = report(rows, "how much have I spent", speaker="roma")
    if "Atlas" in mine or "0.50" not in mine:
        problem(f"app/spend.py: in Roma's room, 'I' is Roma's spend:\n{mine}")


def check_account_helpers() -> None:
    """A create previews the API body and does not call DataSift until commit."""
    sys.path.insert(0, str(REPO / "clients"))
    from datasift_account import custom_field_body, filter_preset_body, map_filter_body

    body = custom_field_body(label="Notice Type", field_type="select", group_id=1, options=["Foreclosure"])
    if body.get("options") != [{"label": "Foreclosure"}] or "password" in json.dumps(body).lower():
        problem("clients/datasift_account.py: a custom field body is wrong")
    preset = filter_preset_body(folder="folder-uuid", title="County Hot", must={"status": "lead"})
    if preset["filters"]["must"] != {"status": "lead"} or preset["folder"] != "folder-uuid":
        problem("clients/datasift_account.py: a filter preset body is wrong")
    if map_filter_body(name="Obituaries", filter_data={}, auto_add=True)["auto_add_enabled"] is not True:
        problem("clients/datasift_account.py: a SiftMap filter did not keep auto-add")
    check_account_library()
    from datasift_account import property_body

    one = property_body(street="110 Hawkins Rd", city="Knoxville", state="TN", postal_code="37920", company="Hawkins LLC")
    if "first_name" in one["owner"] or one["owner"].get("company") != "Hawkins LLC":
        problem("clients/datasift_account.py: a company owner should not send a blank first name")


def check_account_library() -> None:
    """Runs every DataSift action against a fake account: nothing reaches DataSift, and no write goes out unasked."""
    import datasift_account as lib

    uid = "11111111-2222-4333-8444-555555555555"
    sent: list[tuple[str, str, object]] = []
    finder_params: list[tuple[str, object]] = []

    class Fake(lib.Account):
        broke = False

        def _call(self, method, path, *, body=None, params=None, base="api", as_get=False, pace=True):
            sent.append(("GET" if as_get else method, path, body))
            finder_params.append((path, params))
            if "market-finder" in path:
                return self._finder(path)
            if path.endswith("/compile/"):
                return {"query": body["filters"]}
            if method == "GET" and "/custom-fields/" in path:
                return {"count": 1, "results": [{"uuid": uid, "id": 1, "label": "Notice", "field_type": "text"}]}
            if path.endswith("/property-usage/view/"):
                return {"out_of_usage": self.broke}
            row = {"uuid": uid, "title": "Hot", "property_usage": {"credits_enabled": True, "usage_state": "normal"}, "type": "properties", "properties_count": "7",
                   "filters": {"must": {"skiptraced": 0}}, "filter_data": {"filters": {"beds_min": 3}}, "columns": [{"uuid": uid, "title": "New"}]}
            return {"count": 10 if as_get else 99 if path.endswith("/property/") else 1, "results": [row], **row}

        def request(self, path, *, method="GET", body=None, params=None, method_override=None, timeout=20.0, pace=True):
            return self._call(
                "GET" if method_override == "GET" else method,
                path,
                body=body,
                params=params,
                as_get=bool(method_override),
            )

        def _finder(self, path):
            if "counties/zips" in path:
                return {"items": [{"zip_code": "27601", "fips": "37183"}]}
            if path.rstrip("/").endswith("neighborhoods"):
                return [{"code": "n1", "name": "Oakwood"}]
            if path.rstrip("/").split("?")[0].rstrip("/").endswith("states"):
                return {"items": [
                    {"name": "Ohio", "code": "39", "abbreviation": "OH"},
                    {"name": "North Carolina", "code": "37", "abbreviation": "NC"},
                ]}
            if path.rstrip("/").split("?")[0].rstrip("/").endswith("counties"):
                return {"items": [{"name": "Wake", "code": "37183", "state": "NC"}]}
            if "property-types" in path:
                return [{"name": "single family", "metrics": {"num_investor_transactions": 10, "median_sale_price": 200000}}]
            if "buy-box/recommendations" in path:
                return {"data": [{"year_built_low": 1946, "year_built_high": 2010, "property_value_low": 62000,
                                  "property_value_high": 739069, "bedrooms_count_low": 2, "bedrooms_count_high": 5,
                                  "bath_count_low": 1, "bath_count_high": 3, "living_area_sqft_low": 750,
                                  "living_area_sqft_high": 2859}]}
            if "buy-box/metrics" in path:
                return {"totalCount": 100, "investorCount": 40, "buyBoxMatch": 72.34}
            if path.rstrip("/").split("?")[0].rstrip("/").endswith("metrics"):
                return {"num_investor_transactions": 100, "homes_on_market": 50, "median_sale_price": 300000,
                        "gross_rental_yield": 0.072, "market_strength_score": 80}
            if "paginated" in path:
                return {"total": 1, "data": [{"property_fields": {"zip": "27601", "code": "27601"},
                                             "metrics": {"num_investor_transactions": 12, "median_sale_price": 250000}}]}
            if "back-testing/filters" in path:
                return {"dates": ["2026-10-01"]}
            if "conversion" in path:
                return {"selectedTotals": {"totalTransactions": 20, "investorTransactions": 10,
                                           "inOurListTransactions": 7, "conversionRate": 70},
                        "monthly": [{"month": "2026-10-01", "totalTransactions": 20, "investorTransactions": 10,
                                     "inOurListTransactions": 7, "conversionRate": 70}]}
            if "insights" in path:
                return [{"category": "investor_score", "buckets": [{"label": "91 – 100", "count": 4, "percentage": 20}]}]
            if "back-testing/properties" in path:
                return {"total": 2, "items": [{
                    "property_address": "1 Main St", "property_city": "Raleigh", "state": "NC",
                    "property_zip": "27601", "county": "Wake", "sale_amount": 250000,
                    "sale_date": 20261015, "investor_score": 72, "buyer_full_name": "SECRET LLC",
                    "distressor_data": {"is_senior_homeowners": True, "is_high_equity": False},
                }]}
            return {}

    values = {"preset": "Hot", "folder": "Hot", "list": "Hot", "tag": uid, "record": uid, "records": uid, "address": "1 Main",
              "county": "Wake", "state": "NC",
              "filters": {"must": {"any_lists": ["Hot"]}}, "must": {"any_tags": ["Hot"]}, "fields": {"title": "x"},
              "values": {"Notice": "x"}, "property_id": "5", "day": "2026-12-09", "body": {"address": {"street": "1 Main St"}}, "query": {"filters": {"x": 1}},
              "filter_data": {"x": 1}, "phones": "8655550100", "hotness": 3, "words": "task",
              "file_path": str(REPO / "README.md"), "filename": "README.md",
              "method": "GET", "path": "/api/internal/list/"}
    fake = Fake()
    reads = {"/api/internal/property/skip-trace/", "/api/internal/property/visual-distress/"}  # dry_run only
    for name, spec in lib.ACTIONS.items():
        sent.clear()
        try:
            extra = {"title": "x"} if name in {
                "update-filter-preset", "update-status", "update-board", "update-column",
            } else {}
            if name in {"update-custom-field-group", "update-sequence", "update-custom-field"}:
                extra = {"fields": {"title": "x"}}
            if name == "create-sequence":
                extra = {
                    "trigger": "task.completed",
                    "folder": uid,
                    "actions": [{"action": "property-tasks-delete-all", "payload": {"label": "property.tasks.delete_all"}}],
                }
            plan = fake.run(name, {**{k: values.get(k, uid) for k in spec["required"]}, **extra})
        except Exception as e:  # noqa: BLE001
            problem(f"clients/datasift_account.py: {name} does not run: {type(e).__name__}: {e}")
            continue
        for method, path, body in sent:
            dry = path in reads and isinstance(body, dict) and body.get("dry_run") is True
            # map-detail under the per-pull cap opens without a confirm code.
            if name == "map-detail":
                continue
            if method != "GET" and path not in lib.READ_POSTS and not dry:
                problem(f"clients/datasift_account.py: {name} sent {method} {path} without commit")
        if isinstance(plan, dict) and "risk" in plan:
            path = str(plan["path"]).replace("https://map.reisift.io", "").replace("(each)", uid)
            if not lib.find_operation(plan["method"], path) and not lib.CAPTURED_ROUTES.fullmatch(path):
                problem(f"clients/datasift_account.py: {name} writes to {path}, which DataSift does not publish")
            if plan["method"] == "DELETE" and not plan.get("confirm_code"):
                problem(f"clients/datasift_account.py: {name} deletes without a confirm code")

    if fake.run("preset-count", {"preset": "hot"}).get("count") != 10:
        problem("clients/datasift_account.py: preset-count did not return the filtered count")
    if lib.finder_property_types("sfr") != ["single_family_residence"]:
        problem("clients/datasift_account.py: Market Finder property type sfr should become single_family_residence")
    market = fake.run("market-finder", {"county": "Wake County", "state": "nc"})
    if market.get("market") != "Wake, NC" or market.get("summary", {}).get("investor_transactions") != 100:
        problem(f"clients/datasift_account.py: market-finder did not read the county: {market}")
    if market.get("buy_box", {}).get("match_percent") != 72.34 or not market.get("zips"):
        problem(f"clients/datasift_account.py: market-finder dropped the buy box or zips: {market}")
    finder_params.clear()
    filtered = fake.run("market-finder", {"county": "Wake", "state": "NC", "property_types": "sfr"})
    if filtered.get("property_types_filter") != ["single_family_residence"]:
        problem(f"clients/datasift_account.py: market-finder did not keep the sfr filter: {filtered}")
    type_hits = [
        params for path, params in finder_params
        if ("metrics" in path or "paginated" in path)
        and isinstance(params, list)
        and ("propertyTypes[]", "single_family_residence") in params
    ]
    if len(type_hits) < 2:
        problem("clients/datasift_account.py: market-finder sfr did not send propertyTypes[] on the card and the tables")
    sold = fake.run("sold-properties", {"county": "Wake", "state": "NC"})
    if sold.get("totals", {}).get("list_hit_rate") != 70 or not sold.get("investor_score"):
        problem(f"clients/datasift_account.py: sold-properties did not return the back-test: {sold}")
    if sold.get("filters", {}).get("applied", {}).get("states") != "37" or sold["filters"]["applied"].get("counties") != "37183":
        problem(f"clients/datasift_account.py: sold-properties did not record the FIPS filter: {sold.get('filters')}")
    sales = sold.get("sales") or []
    if not sales or sales[0].get("address") != "1 Main St, Raleigh, NC 27601" or sales[0].get("investor_score") != 72:
        problem(f"clients/datasift_account.py: sold-properties dropped the address row: {sales}")
    if sales and "Senior" not in sales[0].get("distressors", []):
        problem(f"clients/datasift_account.py: sold-properties dropped a true distressor: {sales}")
    if "SECRET" in json.dumps(sold):
        problem("clients/datasift_account.py: sold-properties returned a buyer name")
    ohio = fake.run("sold-properties", {"state": "OH", "county": "Ohio"})
    if ohio.get("market") != "Ohio" or ohio.get("filters", {}).get("applied", {}).get("states") != "39":
        problem(f"clients/datasift_account.py: sold-properties did not take a state: {ohio.get('market')} {ohio.get('filters')}")
    if "counties" in (ohio.get("filters") or {}).get("applied", {}):
        problem(f"clients/datasift_account.py: a statewide Sold Properties pull sent a county: {ohio.get('filters')}")
    built = lib.sold_property_query(
        fips="37183", dates=["2026-10-01", "2026-09-01"], months="2026-10",
        zips="27610,27591", distressors="senior, tax delinquent", equity_min=30, property_types="sfr",
    )
    advanced = built["applied"].get("advanced") or {}
    if advanced.get("is_senior_homeowners") is not True or advanced.get("is_recent_deliquent") is not True:
        problem(f"clients/datasift_account.py: distressor aliases did not become flags: {advanced}")
    if advanced.get("equity_percentage_est_min") != 30 or advanced.get("property_type_group_include") != ["single_family_residence"]:
        problem(f"clients/datasift_account.py: equity or property type did not land on advanced: {advanced}")
    if built["applied"].get("zip_codes") != ["27610", "27591"] or built["applied"].get("applyAllFilters") is not True:
        problem(f"clients/datasift_account.py: zip filter or applyAllFilters missing: {built['applied']}")
    if "OR" not in " ".join(built["notes"]):
        problem("clients/datasift_account.py: sold filter notes do not say distressors are OR")
    try:
        lib.sold_property_query(fips="37183", dates=["2026-10-01"], distressors="not-a-distressor")
        problem("clients/datasift_account.py: an unknown Sold Properties distressor was accepted")
    except lib.CRMError:
        pass
    try:
        lib.sold_property_query(fips="37183", dates=["2026-10-01"], months="2019-01")
        problem("clients/datasift_account.py: a month Sold Properties does not publish was accepted")
    except lib.CRMError:
        pass
    for name, args in (
        ("delete-list", {"list": "Hot"}),
        ("skip-trace", {"filters": {"any_lists": ["Hot"]}}),
        ("add-from-map", {"ids": "1"}),
    ):
        sent.clear()
        code = fake.run(name, args)["confirm_code"]
        for wrong in ("", "000000"):
            try:
                fake.run(name, args, commit=True, confirm=wrong)
                problem(f"clients/datasift_account.py: {name} ran without its confirm code")
            except lib.CRMError:
                pass
        if not fake.run(name, args, commit=True, confirm=code).get("commit"):
            problem(f"clients/datasift_account.py: {name} refused its own confirm code")

    one = fake.run("map-detail", {"property_id": "5"})
    if not one.get("opened_without_confirm") or not one.get("detail"):
        problem("clients/datasift_account.py: one map-detail still asked for a confirm code")
    second = fake.run("map-detail", {"property_id": "6"})
    if not second.get("opened_without_confirm"):
        problem("clients/datasift_account.py: a second map-detail pull did not start over")
    over = fake.run("map-detail", {"property_id": ["5", "6"]}, detail_opens_per_pull=1)
    if over.get("opened_without_confirm") or not over.get("confirm_code"):
        problem("clients/datasift_account.py: a pull over the cap opened with no confirm code")
    try:
        fake.run("map-detail", {"property_id": ["5", "6"]}, commit=True, confirm="000000", detail_opens_per_pull=1)
        problem("clients/datasift_account.py: map-detail over the cap ran with the wrong code")
    except lib.CRMError:
        pass
    if not fake.run(
        "map-detail", {"property_id": ["5", "6"]}, commit=True, confirm=over["confirm_code"], detail_opens_per_pull=1
    ).get("commit"):
        problem("clients/datasift_account.py: map-detail over the cap refused its own confirm code")
    for method, path, body in (
        ("POST", "/api/internal/property/smrtdialer/", {}),
        ("PATCH", "/api/internal/credits/settings/", {}),
        ("POST", f"/api/internal/owner/{uid}/sms/", {}),
        ("POST", "/api/internal/owner/delete/", {"select_all": True, "expected_count": 9}),
        ("POST", "/api/internal/property/skip-trace/", {"query": {"must": {"x": 1}}}),
        ("DELETE", f"/api/internal/siftline/board/{uid}/", None),
        ("GET", "/api/internal/../token/", None),
        ("GET", "/properties/detail/5/", None),
        ("POST", "/api/internal/property-usage/view/", {"dataflik_id": 5}),
        ("GET", "https://example.com/", None),
    ):
        sent.clear()
        try:
            fake.run("api-call", {"method": method, "path": path, "body": body}, commit=True)
            problem(f"clients/datasift_account.py: api-call allowed {method} {path}")
        except lib.CRMError:
            if sent:
                problem(f"clients/datasift_account.py: a refused api-call still sent {sent}")

    # Out of usage: the details must not load.
    fake.broke = True
    sent.clear()
    try:
        fake.map_detail("5", commit=True)
        problem("clients/datasift_account.py: map-detail opened a property with no usage left")
    except lib.CRMError:
        if any("/properties/detail/" in path for _, path, _ in sent):
            problem("clients/datasift_account.py: map-detail loaded details with no usage left")
    try:
        fake.create_map_filter("x", {"filters": {}}, auto_add=True)
        problem("clients/datasift_account.py: an auto-add filter was made without a limit")
    except lib.CRMError:
        pass

    from app import skills as chat_skills

    account_dir = find_skill_dir(REPO, "datasift-account")
    if account_dir is None:
        problem("Skills/.../datasift-account not found")
        return
    script = account_dir / "scripts" / "account_ops.py"
    try:
        module = chat_skills._load_module(script)
    except Exception as e:  # noqa: BLE001 — same loader the gateway uses
        problem(f"{script.relative_to(REPO).as_posix()} does not import ({type(e).__name__}: {e})")
        return
    preview = module.run("create-filter-folder", title="Hot Lists")
    result = preview.get("result") or {}
    if preview.get("exit_code") != 0 or result.get("commit") is not False:
        problem(f"datasift-account create ran or failed closed: {preview}")

    # The client still supports approved specialist writes. The shared tool cannot commit one.
    # Adapter resolves skills_dir/<skill>/… — category folder acts as that parent.
    class Stub:
        skills_dir = account_dir.parent

    tool = chat_skills._account_ops(Stub())  # type: ignore[arg-type]
    real, lib.Account = lib.Account, Fake
    try:
        ask = {"action": "delete-list", "args": {"list": uid}}
        code = fake.run("delete-list", ask["args"])["confirm_code"]
        preview = tool.run(ask)["result"]
        if preview.get("commit") is not False or preview.get("confirm_code"):
            problem("app/skills.py: shared previews cannot offer a commit path")
        for adapter in (tool, chat_skills._account_ops(Stub())):  # type: ignore[arg-type]
            sent.clear()
            if adapter.run({**ask, "commit": True, "confirm": code}).get("ok") or sent:
                problem("app/skills.py: shared account access committed a delete")
    finally:
        lib.Account = real


def check_discord_split() -> None:
    """A reply longer than Discord's 2,000-character cap is posted in pieces, not cut off."""
    from app.discord_api import MAX_MESSAGE, _chunk

    if _chunk("short reply") != ["short reply"]:
        problem("app/discord_api.py: a short reply should stay one post")
    word = "alpha "
    long = (word * 400).strip() + "\n\n" + (word * 400).strip()
    parts = _chunk(long)
    if len(parts) < 2:
        problem("app/discord_api.py: a long reply should become a second post")
    if any(len(part) > MAX_MESSAGE for part in parts):
        problem("app/discord_api.py: a Discord post is over 2,000 characters")
    if "".join(parts).count("alpha") != long.count("alpha"):
        problem("app/discord_api.py: splitting a reply dropped words")
    spaced = ("word " * 600).strip()
    if any(piece.split()[-1] != "word" for piece in _chunk(spaced)):
        problem("app/discord_api.py: a post was cut mid-word when a space was available")


def check_voice() -> None:
    """join me on voice picks one employee and does not go through chat."""
    import os

    from app.channels import Room
    from app.voice import is_join, is_leave, speak, voice_id, voice_ready, who_joins, who_leaves

    room = Room("team", "general", ("atlas", "diggs", "reed", "roma", "quinn"))
    if not is_join("join me on voice") or not is_join("Reed, join me on voice"):
        problem("app/voice.py: 'join me on voice' should be the phrase")
    if is_join("join me later") or is_join("hello world"):
        problem("app/voice.py: a normal message should not join voice")
    if who_joins(room, "reed, join me on voice", "atlas") != "reed":
        problem("app/voice.py: naming Reed should send Reed into voice")
    if who_joins(room, "join me on voice", "atlas") != "atlas":
        problem("app/voice.py: an unnamed join should be the bot that heard it")
    if who_joins(room, "what did reed say", "atlas") is not None:
        problem("app/voice.py: mentioning Reed in a sentence should not join voice")
    if not is_leave("leave voice") or not is_leave("Reed, leave voice"):
        problem("app/voice.py: 'leave voice' should be the phrase")
    if is_leave("leave the voice") or is_leave("join me on voice"):
        problem("app/voice.py: only the last two words leave voice should disconnect")
    if who_leaves(room, "reed, leave voice", "atlas") != "reed":
        problem("app/voice.py: naming Reed should pull Reed out of voice")
    if who_leaves(room, "leave voice", "atlas") != "atlas":
        problem("app/voice.py: an unnamed leave should be the bot that heard it")
    names = (
        "ELEVENLABS_API_KEY",
        "ELEVENLABS_VOICE_ID",
        "ELEVENLABS_VOICE_ID_ATLAS",
        "ELEVENLABS_VOICE_ID_REED",
    )
    saved = {key: os.environ.get(key) for key in names}
    try:
        os.environ["ELEVENLABS_VOICE_ID"] = "shared-voice"
        os.environ["ELEVENLABS_VOICE_ID_REED"] = "reed-voice"
        os.environ.pop("ELEVENLABS_VOICE_ID_ATLAS", None)
        os.environ.pop("ELEVENLABS_API_KEY", None)
        if voice_id("reed") != "reed-voice" or voice_id("atlas") != "shared-voice":
            problem("app/voice.py: Reed's voice id should win, and Atlas should use the shared one")
        if speak("hi", "reed") is not None:
            problem("app/voice.py: speak should stay quiet when the key is not set")
        if voice_ready("atlas"):
            problem("app/voice.py: voice is not ready without the ElevenLabs key")
        os.environ["ELEVENLABS_API_KEY"] = "present"
        if not voice_ready("atlas"):
            problem("app/voice.py: voice is ready when the key and a voice id are set")
        os.environ.pop("ELEVENLABS_VOICE_ID", None)
        os.environ.pop("ELEVENLABS_VOICE_ID_ATLAS", None)
        if voice_ready("atlas"):
            problem("app/voice.py: voice is not ready without a voice id")
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    from array import array

    from app.ear import Ear

    def tone(seconds: float, amp: int) -> bytes:
        count = int(48_000 * 2 * seconds)
        return array("h", [amp] * count).tobytes()

    ear = Ear(silence_s=0.5, min_s=0.3)
    if ear.push(tone(0.4, 4000)) is not None:
        problem("app/ear.py: speech without a pause is not a finished sentence")
    heard = ear.push(tone(0.6, 0))
    if heard is None or heard.kind != "turn" or not heard.wav.startswith(b"RIFF"):
        problem("app/ear.py: a pause after speech should be one wav")
    if ear.push(tone(0.2, 0)) is not None:
        problem("app/ear.py: silence alone should not be a sentence")
    breath = Ear(silence_s=1.0, breath_s=0.2, breath_after=0.3, min_s=0.3)
    if breath.push(tone(0.4, 4000)) is not None:
        problem("app/ear.py: the start of a sentence is not a breath")
    paused = breath.push(tone(0.25, 0))
    if paused is None or paused.kind != "breath":
        problem("app/ear.py: a short pause in a sentence is a breath, not the end")
    if breath.push(tone(0.2, 4000)) is not None:
        problem("app/ear.py: talking again after a breath is not a new turn")
    held = Ear()
    if held.push(tone(0.5, 4000)) is not None:
        problem("app/ear.py: speech without a pause is not a finished sentence")
    if held.push(tone(0.5, 0)) is not None or not held.mid_sentence():
        problem("app/ear.py: half a second of quiet is still their sentence")
    done = held.push(tone(0.7, 0))
    if done is None or done.kind != "turn":
        problem("app/ear.py: a real stop, past a second, is the end of the turn")
    room = Ear()
    quiet = tone(0.02, 200)
    if room.opened(quiet) != b"\x00" * len(quiet):
        problem("app/ear.py: room noise under the floor should be silence")
    if not any(room.opened(tone(0.02, 4000))):
        problem("app/ear.py: speech above the floor should pass")
    from app.talk import conversation_mode

    still, declared = conversation_mode("we're gonna enter into training mode", False, operator_place=True)
    if not still or declared != "operator":
        problem("app/talk.py: declaring training mode is still the operator talking")
    on, playing = conversation_mode("I got your text", still, operator_place=True)
    if not on or playing != "training":
        problem("app/talk.py: the next sentence after training mode is the practice")
    off, back = conversation_mode("done training", on, operator_place=True)
    if off or back != "operator":
        problem("app/talk.py: done training leaves the practice")
    locked, seller = conversation_mode("enter training mode", False, operator_place=False)
    if locked or seller != "seller":
        problem("app/talk.py: a seller place cannot enter training mode")
    from app.discord_gateway import _line_open
    from app.runner import _OPERATOR_VOICE, _SPOKEN_FLOW, _spend_asked, operator_schemas, voice_messages
    from app.registry import load_agents as _load

    if not _line_open("Is 110 Hawkins Road inside of our"):
        problem("app/discord_gateway.py: a line that stops on 'our' is still open")
    if _line_open("Is 110 Hawkins Road inside of our account"):
        problem("app/discord_gateway.py: a finished question is a turn")
    if "finish the thought" not in _SPOKEN_FLOW:
        problem("app/runner.py: spoken turns should not tell him to finish the thought")
    _agents = _load()
    _practice = next((n for n, a in _agents.items() if a.practice == "seller"), next(iter(_agents)))
    for _name, _mode in (*((n, "operator") for n in _agents), (_practice, "training"), (_practice, "seller")):
        _system, _ = voice_messages(_agents[_name], "what do you think about that", "1", mode=_mode)
        if _SPOKEN_FLOW not in _system:
            problem(f"app/runner.py: {_name} {_mode} voice is missing the shared turn-taking")

    schemas = operator_schemas([])
    if not any(s.get("name") == "web_search" and s.get("type") == "web_search_20250305" for s in schemas):
        problem("app/runner.py: an operator turn should be able to look a market up")
    if "web_search" not in _OPERATOR_VOICE or "Do not call tools" in _OPERATOR_VOICE:
        problem("app/runner.py: operator voice should reason, look up, and run a skill when asked")
    if "Drive" not in _OPERATOR_VOICE or "one digit at a time" not in _OPERATOR_VOICE:
        problem("app/runner.py: operator voice should say numbers and street suffixes as words")
    from app.discord_gateway import _stop_targets
    from app.speech import for_mouth

    if _stop_targets("stop by the house", busy=False) is not None:
        problem("app/discord_gateway.py: 'stop by the house' is not a halt")
    if _stop_targets("wait until Friday", busy=False) is not None:
        problem("app/discord_gateway.py: 'wait until Friday' is not a halt")
    if _stop_targets("No, Roma, stop. You don't need Diggs", busy=False) is None:
        problem("app/discord_gateway.py: 'No, Roma, stop' should halt")
    if _stop_targets("Stop cutting me off, Roma", busy=True) is None:
        problem("app/discord_gateway.py: 'Stop cutting me off, Roma' should halt")
    if _stop_targets("yo, stop", busy=False) is None:
        problem("app/discord_gateway.py: 'yo, stop' should halt")
    if _stop_targets("hold on", busy=True) is None or _stop_targets("no no", busy=True) is None:
        problem("app/discord_gateway.py: hold on / no no while she is talking should halt")
    if _stop_targets("no no", busy=False) is not None:
        problem("app/discord_gateway.py: 'no no' while nobody is talking is not a halt")
    if _stop_targets("No, I don't care about that", busy=True) is None:
        problem("app/discord_gateway.py: 'I don't care' should halt")
    if _stop_targets("I didn't ask about Ben Ledger", busy=False) is None:
        problem("app/discord_gateway.py: 'I didn't ask' should halt and not start a new answer")
    if _stop_targets("I don't care about that, check Wake sold properties", busy=True) is not None:
        problem("app/discord_gateway.py: a rejection that names sold properties is a new ask")
    for _phrase in (
        "stop talking",
        "shut up",
        "be quiet",
        "hush",
        "silence",
        "that's enough",
        "never mind",
        "knock it off",
        "cut it out",
        "zip it",
        "quit talking",
        "please stop",
        "everyone stop",
        "stop it",
    ):
        if _stop_targets(_phrase, busy=False) is None:
            problem(f"app/discord_gateway.py: {_phrase!r} should be a master halt")
    if _stop_targets("pause the list", busy=False) is not None:
        problem("app/discord_gateway.py: 'pause the list' is not a halt")
    if _stop_targets("enough inventory in Wake", busy=False) is not None:
        problem("app/discord_gateway.py: 'enough inventory' is not a halt")
    if _spend_asked("Yes. Let's see there", ""):
        problem("app/runner.py: 'let's see there' is not a spend question")
    if not _spend_asked("how much did Roma spend", ""):
        problem("app/runner.py: 'how much did Roma spend' should read the ledger")
    said = for_mouth("ARV is $162,000 and the house is 1,234 square feet, built in 1992.")
    if "one hundred sixty-two thousand" not in said or "one thousand two hundred thirty-four" not in said:
        problem(f"app/speech.py: numbers should be words:\n{said}")
    if "one nine nine two" in said or "1,234" in said:
        problem(f"app/speech.py: a year and a count should not stay digits:\n{said}")
    address = for_mouth("4260 Key Largo Dr and 123 N Main St, Jacksonville, FL 32218")
    if "Drive" not in address or "North Main Street" not in address or "Florida" not in address:
        problem(f"app/speech.py: street suffixes and the state should be words:\n{address}")
    if re.search(r"\b(?:Dr|St|FL)\b", address):
        problem(f"app/speech.py: an abbreviation was left for the mouth:\n{address}")
    if "three twenty-two eighteen" not in address:
        problem(f"app/speech.py: a zip should be grouped, not one digit at a time:\n{address}")
    from clients.datasift_account import CRMError, neighborhood_matches
    from clients.datasift_account import Account

    hoods = ["Adams Mountain Rd", "Apex East", "Apex North", "Historic Oakwood"]
    if neighborhood_matches("Historic Oakwood", hoods) != ["Historic Oakwood"]:
        problem("datasift_account: an exact neighborhood name should be that name")
    if neighborhood_matches("Historic Oakwood, NC", hoods) != ["Historic Oakwood"]:
        problem("datasift_account: 'Name, ST' should resolve to the county list name")
    if neighborhood_matches("Apex", hoods) != ["Apex East", "Apex North"]:
        problem("datasift_account: a short name should return every neighborhood that starts with it")
    if neighborhood_matches("no such place", hoods):
        problem("datasift_account: an unknown neighborhood should match nothing")
    try:
        Account.map_search(Account.__new__(Account), {"neighborhood": "Oakwood"})
    except CRMError as exc:
        if "county" not in str(exc).lower():
            problem(f"datasift_account: a neighborhood with no county should say so: {exc}")
    except Exception as exc:
        problem(f"datasift_account: a neighborhood with no county should raise CRMError, got {type(exc).__name__}")
    else:
        problem("datasift_account: a neighborhood with no county should not search")
    from app.runner import skill_was_requested

    if skill_was_requested("I was curious what you think about the Citrus County market"):
        problem("app/runner.py: a market opinion should not run a skill")
    if skill_was_requested("is it a better flipper market"):
        problem("app/runner.py: a market opinion should not run a skill")
    if not skill_was_requested("check the doors to deal in Citrus"):
        problem("app/runner.py: asking to check doors to deal should run the skill")
    if not skill_was_requested("pull the record on 12 Main"):
        problem("app/runner.py: asking to pull the record should run the skill")
    if not skill_was_requested(
        "can you see if one ten Hawkins Road is inside of our count", "datasift-record-lookup"
    ):
        problem("app/runner.py: asking if an address is in the account should run the lookup")
    if skill_was_requested("can you see if one ten Hawkins Road is inside of our count", "doors-to-deal"):
        problem("app/runner.py: an address check should not run doors to deal")
    if not skill_was_requested(
        "Hey, Diggs. Is 110 Hawkins Road inside of our account?", "datasift-record-lookup"
    ):
        problem("app/runner.py: 'inside of our account' with a street number should run the lookup")
    if skill_was_requested("what do you think about the Citrus County market", "datasift-record-lookup"):
        problem("app/runner.py: a market opinion should not run the record lookup")
    if skill_was_requested("what do you think about the Citrus County market", "datasift-account"):
        problem("app/runner.py: a market opinion should not run the account")
    if not skill_was_requested("pull Market Finder for Wake County", "datasift-account"):
        problem("app/runner.py: Market Finder should run the account")
    if not skill_was_requested("what does Sold Properties say for Wake", "datasift-account"):
        problem("app/runner.py: Sold Properties should run the account")
    if skill_was_requested("what do you think about doors to deal in Citrus", "doors-to-deal"):
        problem("app/runner.py: wondering about doors to deal should stay ideation")
    if not skill_was_requested("check the doors to deal in Citrus", "doors-to-deal"):
        problem("app/runner.py: an order to check doors to deal should run it")
    if skill_was_requested("what would comps look like in that pocket", "real-estate-comping"):
        problem("app/runner.py: wondering about comps should stay ideation")
    if not skill_was_requested("run comps on 12 Main", "real-estate-comping"):
        problem("app/runner.py: an order to run comps should run the skill")
    if skill_was_requested("how would a rehab pencil on a full gut", "rehab-estimator"):
        problem("app/runner.py: wondering about rehab should stay ideation")
    if not skill_was_requested("do the rehab on 12 Main", "rehab-estimator"):
        problem("app/runner.py: an order to do the rehab should run the skill")
    if not skill_was_requested(
        "Uh, Wake County",
        "datasift-account",
        prior="tell me how many investor transactions happened in that county",
    ):
        problem("app/runner.py: naming the county should run the sold-properties pull he already asked for")
    if skill_was_requested("Uh, Wake County", "datasift-account"):
        problem("app/runner.py: a county with no earlier ask is not a pull")
    if not skill_was_requested(
        "Which zip code had the most amount of transactions in it?",
        "datasift-account",
        prior="how many investor transactions in Citrus County",
    ):
        problem("app/runner.py: a zip follow-up should run the pull")
    if not skill_was_requested(
        "Roma, are you pulling that information?",
        "datasift-account",
        prior="investor transactions in Citrus County",
    ):
        problem("app/runner.py: asking if the pull is running should run it")
    from app.runner import _continues_thread

    if not _continues_thread(
        "what about the top one",
        "You: Citrus County had 400 investor transactions.",
    ):
        problem("app/runner.py: a follow-up about what she just said should continue the pull")
    if _continues_thread("what do you think about hiring", "You: 400 investor transactions in Citrus."):
        problem("app/runner.py: a new opinion is not a continuation of the pull")
    if not skill_was_requested("run it", "doors-to-deal", prior="I was thinking doors to deal for Wake"):
        problem("app/runner.py: run it after naming doors to deal should execute that skill")
    if skill_was_requested("what do you think about the Citrus County market", "farm-rank"):
        problem("app/runner.py: a market opinion should not run farm rank")
    if not skill_was_requested("run a market analysis for Wake County", "market-analysis"):
        problem("app/runner.py: a market analysis should run the market-analysis skill")
    if skill_was_requested("run a market analysis for Wake County", "farm-rank"):
        problem("app/runner.py: a full market analysis runs in one market_analysis call, not piece by piece")
    if skill_was_requested("run a market analysis for Wake County", "doors-to-deal"):
        problem("app/runner.py: a market analysis should not run doors to deal")
    if skill_was_requested("run a market analysis for Wake County", "closed-deal-overlay"):
        problem("app/runner.py: a market analysis with no deals should not run the closed-deal overlay")
    if not skill_was_requested("pull the demand score for Wake", "demand-score"):
        problem("app/runner.py: asking for Demand Score should run the skill")
    if not skill_was_requested("rank the farm in Wake", "farm-rank"):
        problem("app/runner.py: asking to rank the farm should run farm rank")
    if not skill_was_requested("pull the buy box for Wake", "buy-box"):
        problem("app/runner.py: asking for the buy box should run the skill")
    if skill_was_requested("what do you think about the buy box", "buy-box"):
        problem("app/runner.py: wondering about the buy box should stay ideation")
    if skill_was_requested("run it", "real-estate-comping", prior="I was thinking doors to deal for Wake"):
        problem("app/runner.py: run it after doors to deal should not run comps")
    from app.runner import heard_for_voice

    if heard_for_voice("Is 110 Hawkins Road in our county?") != "Is 110 Hawkins Road in our account?":
        problem("app/runner.py: 'in our county' from the ear should be read as account")
    if heard_for_voice("what do you think about the Citrus County market") != "what do you think about the Citrus County market":
        problem("app/runner.py: a named county should stay a county")
    wheelchair = heard_for_voice("Tell me what you know about the soul wheelchair and functionality.")
    if wheelchair != "Tell me what you know about the sold properties and functionality.":
        problem(f"app/runner.py: soul wheelchair should be sold properties:\n{wheelchair}")
    from app.scribe import URL as _scribe_url

    if "keyterms=Sold+Properties" not in _scribe_url and "keyterms=Sold%20Properties" not in _scribe_url:
        problem("app/scribe.py: the live ear should be biased toward Sold Properties")
    from app.scope import question as _scope_question

    if _scope_question(heard_for_voice("Tell me what you know about the soul wheelchair and functionality.")):
        problem("app/scope.py: a corrected sold-properties line should reach the model")
    if not _scope_question("tell me what you know about wheelchairs"):
        problem("app/scope.py: wheelchairs should get a steering question")
    if not _scope_question("what's the weather today"):
        problem("app/scope.py: the weather should get a steering question")
    if not _scope_question("What is the weather in Ohio?"):
        problem("app/scope.py: outdoor weather stays out even with a state")
    if _scope_question("Pull market weather for Citrus County, FL. Single family only."):
        problem("app/scope.py: market weather is in scope")
    if _scope_question("Pull Market Finder weather for Wake County"):
        problem("app/scope.py: Market Finder weather is in scope")
    if _scope_question("what do you think about the Wake county market"):
        problem("app/scope.py: a market question is in scope")
    if _scope_question("I know you can hear me"):
        problem("app/scope.py: checking the mic is in scope")
    if _scope_question("yes let's see there"):
        problem("app/scope.py: a short follow-on is in scope")
    if _scope_question("how much did Roma spend"):
        problem("app/scope.py: a spend question is in scope")
    if _scope_question("the second one", prior="Wake county sold properties"):
        problem("app/scope.py: a follow-up to a deal question is in scope")
    _runner_src = (REPO / "app" / "runner.py").read_text(encoding="utf-8")

    def _fn_body(src: str, name: str) -> str:
        rest = src.split(name, 1)[-1]
        kept = []
        for line in rest.splitlines():
            if line.startswith("def ") or line.startswith("async def "):
                break
            kept.append(line)
        return "\n".join(kept)

    for _fn in ("def _operator_reply", "async def iter_operator_voice", "def _team_chat"):
        if "scope.question" not in _fn_body(_runner_src, _fn):
            problem(f"app/runner.py: {_fn} must run the shared scope check")
    if "scope_question" not in (REPO / "app" / "talk.py").read_text(encoding="utf-8"):
        problem("app/talk.py: training voice must run the shared scope check")
    if "app/scope.py" not in (REPO / "TEAM.md").read_text(encoding="utf-8"):
        problem("TEAM.md: every agent, including a new one, is told the scope check is shared")
    if "app/scope.py" not in (REPO / "guides" / "HOW_TO_ADD_AN_AGENT.md").read_text(encoding="utf-8"):
        problem("guides/HOW_TO_ADD_AN_AGENT.md: a new employee must inherit the scope check")


def check_image() -> None:
    """Fly only has what the Dockerfile copies. The brain has to be in the image."""
    text = (REPO / "Dockerfile").read_text(encoding="utf-8")
    if "COPY brain/" not in text:
        problem("Dockerfile does not copy brain/ into the image, so deployed agents have an empty brain")
    if "channels.yaml" not in text:
        problem("Dockerfile does not copy channels.yaml")
    if "ffmpeg" not in text:
        problem("Dockerfile does not install ffmpeg, so a voice channel cannot play audio")
    if "-r requirements-cloud.txt" not in text or "verify_setup.py --image" not in text:
        problem("Dockerfile must install requirements-cloud.txt and run verify_setup.py --image, or Fly can't reach the database")


def check_replays() -> None:
    """A short, offline release gate. Never select an external bus or spend tokens here.

    Runs in its own process with no service keys. Every skill's declared tests run too, and have to
    have called that skill's own script: the copy in Skills/ and each installed copy."""
    import skill_tests
    from app import skills
    from app.registry import load_agents

    names = [
        "test_ab_routing",
        "test_quotes",
        "test_llm.ModelTests",
        "test_llm.BrainTierTests",
        "test_llm.SkillTierTests",
        "test_siftos.SiftOSTests",
        "test_shared_work.InMemory",
        "test_handoffs.Handoffs",
        "test_approval_questions.ApprovalQuestions",
        "test_objectives.ObjectiveTests",
        "test_outcomes",
        "test_agent_access.Access",
        "test_agent_access.WriteApprovalGate",
        "test_agent_access.FrozenApproval",
        "test_agent_access.SequenceSwitch",
        "test_limits",
        "test_skill_runs",
        "test_rehab_price_book",
        "test_skill_tests",
        "test_live_team",
        "test_custom_team",
        "test_new_agent",
        "test_learning",
        "test_lesson_chat.LessonChat",
        "test_team_core",
        "test_comm_intel",
        "test_usage_policy",
        "test_quoted_requests",
        "test_property_resolver",
        "test_skill_dependencies",
        "test_assignments",
        "test_skill_template",
        "test_kpi_engine",
        "test_discord_flow.DiscordFlow",
        "test_listening",
        "test_supervisor.GatewayTests",
        "test_setup",
        "test_setup_schedules",
        "test_throttle",
        "test_batch",
        "test_playbooks",
    ]
    # Linux CI can run the real kernel timeout as well as the restart simulations.
    if os.name == "posix":
        names.append("test_supervisor.SupervisorTests")
    if voice_missing():
        names = [name for name in names if name not in VOICE_ONLY]
    declared = skill_tests.declared()
    report, output = skill_tests.run_apart(sorted({*names, *(t for tests in declared.values() for t in tests)}))
    if not report or any(row["outcome"] == "failed" for row in report.values()):
        problem("Offline conversation, voice, access, model routing or fallback check failed:\n" + output)
    elif skipped := [f"{test} ({row['why']})" for test, row in report.items() if row["outcome"] == "skipped"]:
        # A skipped release check is not a pass.
        problem("Offline checks were skipped, so they did not pass: " + "; ".join(skipped))
    for skill in sorted(set(declared) - set(skills._ADAPTERS)):
        problem(f"reference/skill-tests.yaml names {skill}, which isn't a skill in app/skills.py")
    copies = {skill: find_skill_dir(REPO, skill) for skill in skills._ADAPTERS}
    found = [gap for skill, folder in copies.items() if folder
             for gap in skill_tests.gaps(skill, folder, report, declared)]
    for agent in load_agents().values():
        found += [f"{agent.name}/{gap}" for skill in agent.installed_skills()
                  for gap in skill_tests.gaps(skill, agent.skills_dir / skill, report, declared)]
    for gap in dict.fromkeys(found):
        problem(gap)


def check_manifests_and_assignments(agents: dict) -> None:
    """Each skill's skill.yaml matches its code; each agent's assignments are well formed, name
    installed skills, hold every step a playbook needs, and match the tested lock."""
    import assignments
    import skill_manifest

    from app import fingerprint
    from app.registry import assignment_problems

    for p in skill_manifest.problems():
        problem(p)
    for agent in agents.values():
        raw = (yaml.safe_load((agent.cwd / "agent.yaml").read_text(encoding="utf-8")) or {}).get("assignments")
        for p in assignment_problems(agent.name, raw):
            problem(f"agents/{agent.name}/agent.yaml assignments: {p}")
        installed = set(agent.installed_skills())
        for skill in sorted(set(agent.assignments) - installed):
            problem(f"agents/{agent.name}/agent.yaml assignments: {skill} isn't installed on {agent.name}")
        for skill in sorted(installed):
            for step in fingerprint.steps(agent.skills_dir / skill):
                if step not in installed:
                    problem(f"agents/{agent.name}: {skill} runs {step} as a step, which isn't installed. "
                            f"Run: python scripts/install_skill.py {step} {agent.name}")
    if not assignments.LOCK.is_file():
        problem("reference/assignments.lock is missing. Run: python scripts/assignments.py accept")
        return
    for key, pieces in assignments.changes().items():
        problem(f"{key} changed since its tests last passed ({', '.join(pieces)}). "
                "Run: python scripts/assignments.py accept")


def check_templates() -> None:
    """The skill and agent templates in templates/ build, validate and pass their offline fixture."""
    from ab_test_skill import validate

    from app.registry import assignment_problems

    skill = REPO / "templates" / "skill"
    agent = REPO / "templates" / "agent"
    for path in (skill / "SKILL.md", skill / "ab_cases.yaml", skill / "scripts" / "tag_report.py",
                 skill / "adapter.py.txt", skill / "test_example.py.txt", skill / "fixture.json", agent / "agent.yaml", agent / "CLAUDE.md",
                 agent / "brain" / "learning.md", agent / "brain" / "identity.yaml",
                 REPO / "scripts" / "create_agent.py", REPO / "scripts" / "init_agent_brain.py",
                 REPO / "scripts" / "review_lesson.py"):
        if not path.is_file():
            problem(f"{path.relative_to(REPO).as_posix()} is missing (guides/HOW_TO_CREATE_A_SKILL.md)")
            return
    try:
        validate(yaml.safe_load((skill / "ab_cases.yaml").read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
        problem(f"templates/skill/ab_cases.yaml: invalid benchmark ({exc})")
    data = yaml.safe_load((agent / "agent.yaml").read_text(encoding="utf-8")) or {}
    if data.get("detail_opens_per_pull", 0) != 0 or data.get("schedules"):
        problem("templates/agent/agent.yaml must start with detail_opens_per_pull: 0 and no schedules")
    for p in assignment_problems("template", data.get("assignments")):
        problem(f"templates/agent/agent.yaml: {p}")


def main() -> int:
    from app.registry import load_agents

    check_imports()
    agents = load_agents()
    if not agents:
        problem("no agents found in agents/*/agent.yaml")
    check_skills(agents)
    check_skill_scripts()
    check_manifests_and_assignments(agents)
    check_templates()
    check_schedules(agents)
    check_team(agents)
    check_lanes(agents)
    check_channels(agents)
    import starter_team

    # These fixtures name the starter team, so they run on a copy of it whatever team is installed.
    with starter_team.pointed_at(starter_team.build(starter_team.scratch())):
        check_routing()
        check_spend()
        check_voice()
    check_no_secrets_tracked()
    check_one_datasift_key()
    check_privacy()
    check_image()
    check_account_helpers()
    check_discord_split()
    check_replays()

    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"OK: {len(agents)} agents, {sum(len(a.installed_skills()) for a in agents.values())} installed skills, "
          f"{sum(len(a.schedules) for a in agents.values())} schedules")
    if why := voice_missing():
        print(f"Not checked here: Discord voice ({why}). It's optional, and GitHub checks it on every push.")
    return 0


if __name__ == "__main__":
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["MEMORY_BUS"] = "1"
    raise SystemExit(main())
