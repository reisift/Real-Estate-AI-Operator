"""Project health check: the mistakes that break the team without a Python error.

    python scripts/check.py

Run by .github/workflows/ci.yml on every push and pull request, before anything deploys.
Needs no API keys. Exits 1 and lists every problem it finds.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

APP_MODULES = [
    "app.config", "app.registry", "app.bus", "app.state", "app.llm", "app.privacy", "app.brain", "app.skills", "app.runner",
    "app.scheduler", "app.dispatcher", "app.hello", "app.spend", "app.main", "app.channels", "app.chat", "app.inbox",
    "app.gateway", "app.discord_api", "app.discord_gateway", "app.slack_api", "app.slack_gateway",
]
_DAYS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

problems: list[str] = []


def problem(msg: str) -> None:
    problems.append(msg)


def check_imports() -> None:
    for name in APP_MODULES:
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
    from app import skills

    for agent in agents.values():
        for skill in agent.installed_skills():
            where = f"agents/{agent.name}/.claude/skills/{skill}"
            canonical = REPO / "Skills" / skill
            if not canonical.is_dir():
                problem(f"{where} has no canonical copy in Skills/{skill}")
            elif _files(canonical) != _files(agent.skills_dir / skill):
                problem(f"{where} doesn't match Skills/{skill}. Run: python scripts/install_skill.py {skill} {agent.name}")
            try:
                front = skills.skill_frontmatter(agent, skill)
            except yaml.YAMLError as e:
                problem(f"{where}/SKILL.md frontmatter isn't valid YAML (quote values containing ': '): {e}")
                continue
            if not (front.get("model") or {}).get("primary"):
                problem(f"{where} has no model.primary, so it's switched off. Run: python scripts/ab_test_skill.py {skill} --apply")
            if skill not in skills._ADAPTERS:
                problem(f"{where} has no tool adapter in app/skills.py _ADAPTERS (guides/HOW_TO_ADD_A_SKILL.md step 4)")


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


def check_team(agents: dict) -> None:
    from app import hello

    for agent in agents.values():
        if agent.cwd.name != agent.name:
            problem(f"agents/{agent.cwd.name}/agent.yaml says name: {agent.name}. The folder and the name must match")
        if agent.next_teammate and agent.next_teammate not in agents:
            problem(f"agents/{agent.name}/agent.yaml: next_teammate '{agent.next_teammate}' isn't an agent")
    for name in hello.CHAIN:
        if name not in agents:
            problem(f"app/hello.py CHAIN lists '{name}', but there's no agents/{name}/agent.yaml")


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
    for text in ("How cool is DataSift", "why datasift", "tell me about datasift"):
        if not is_pitch_trigger(text):
            problem(f"app/hello.py: {text!r} should start the DataSift pitch chain")
    for text in ("How cool is DataSift and pull 123 Main", "tell me about datasift then look up an address"):
        if is_pitch_trigger(text):
            problem(f"app/hello.py: {text!r} is a request, but it starts the DataSift pitch chain")
    rendered = brain.render()
    if not rendered.startswith("## index.md"):
        problem("brain render should open with index.md, the map")
    for needle in (
        "datasift/what-is-datasift.md",
        "datasift/courses.md",
        "datasift/bootcamp.md",
        "datasift/glossary.md",
        "datasift/lead-management.md",
        "anti-ai-style.md",
        "soul.md",
        "CEO / Chief Product Officer",
    ):
        if needle not in rendered:
            problem(f"brain render is missing {needle}; every agent should get the whole brain")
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
            problem(f"app/channels.py: {text!r} calls {got}, but an untagged team message is for the whole room")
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


def check_privacy() -> None:
    """Seller phone numbers reach a model only as their last four digits (app/privacy.py), and
    OpenRouter calls go only to providers that don't store prompts (app/llm.py)."""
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
    if (sent.get("provider") or {}).get("data_collection") != config.OPENROUTER_DATA_COLLECTION:
        problem("app/llm.py: OpenRouter calls don't set provider.data_collection")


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
    team_prompt = _team_system(roster["roma"], {"room": "general", "present": ["atlas", "roma"], "turn": "answer"})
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
    script = REPO / "Skills" / "datasift-account" / "scripts" / "account_ops.py"
    spec = importlib.util.spec_from_file_location("account_ops", script)
    if spec is None or spec.loader is None:
        problem("Skills/datasift-account/scripts/account_ops.py does not load")
        return
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    preview = module.run("create-filter-folder", title="Hot Lists")
    result = preview.get("result") or {}
    if preview.get("exit_code") != 0 or result.get("commit") is not False:
        problem(f"datasift-account create ran or failed closed: {preview}")
    if result.get("path") != "/api/internal/filter-preset-folder/":
        problem(f"datasift-account preview is not the filter-folder route: {result}")
    from datasift_data import add_bulk_plan, add_one_plan, property_body

    one = property_body(street="110 Hawkins Rd", city="Knoxville", state="TN", postal_code="37920", last_name="Hawkins LLC")
    if "first_name" in one["owner"] or one["owner"].get("company") != "Hawkins LLC":
        problem("clients/datasift_data.py: a company owner should not send a blank first name")
    plan = add_one_plan(one)
    bulk = add_bulk_plan(["102752166"])
    if plan.get("commit") is not False or bulk["quote"]["path"].endswith("/quote/") is False:
        problem("clients/datasift_data.py: an add preview must not commit")
    if "properties/search" in json.dumps(plan):
        problem("clients/datasift_data.py: adding one account row must not call SiftMap")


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


def check_image() -> None:
    """Fly only has what the Dockerfile copies. The brain has to be in the image."""
    text = (REPO / "Dockerfile").read_text(encoding="utf-8")
    if "COPY brain/" not in text:
        problem("Dockerfile does not copy brain/ into the image, so deployed agents have an empty brain")
    if "channels.yaml" not in text:
        problem("Dockerfile does not copy channels.yaml")


def main() -> int:
    from app.registry import load_agents

    check_imports()
    agents = load_agents()
    if not agents:
        problem("no agents found in agents/*/agent.yaml")
    check_skills(agents)
    check_schedules(agents)
    check_team(agents)
    check_channels(agents)
    check_routing()
    check_no_secrets_tracked()
    check_privacy()
    check_image()
    check_account_helpers()
    check_spend()
    check_discord_split()

    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"OK: {len(agents)} agents, {sum(len(a.installed_skills()) for a in agents.values())} installed skills, "
          f"{sum(len(a.schedules) for a in agents.values())} schedules")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
