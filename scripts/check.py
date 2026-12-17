"""Project health check: the mistakes that break the team without a Python error.

    python scripts/check.py

Run by .github/workflows/ci.yml on every push and pull request, before anything deploys.
Needs no API keys. Exits 1 and lists every problem it finds.
"""
from __future__ import annotations

import importlib
import json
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
            if not (front.get("model") or {}).get("primary"):
                problem(f"{where} has no model.primary, so it's switched off. Run: python scripts/ab_test_skill.py {skill} --apply")
            if skill not in skills._ADAPTERS:
                problem(f"{where} has no tool adapter in app/skills.py _ADAPTERS (guides/HOW_TO_ADD_A_SKILL.md step 4)")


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
        "datasift/what-is-datasift.md",
        "datasift/courses.md",
        "datasift/bootcamp.md",
        "datasift/glossary.md",
        "datasift/lead-management.md",
        "datasift/acquisitions.md",
        "datasift/features/index.md",
        "datasift/case-studies/index.md",
        "anti-ai-style.md",
        "soul.md",
        "CEO / Chief Product Officer",
    ):
        if needle not in rendered:
            problem(f"brain render is missing {needle}; every agent should get the core pages")
    if len(rendered) > 80_000:
        problem(f"the brain is {len(rendered):,} characters in every prompt; move pages into a library folder")
    if "type: help-article" in rendered:
        problem("a help article is in every prompt; library pages should open only when needed")
    for question, page in (
        ("how do I swap an owner", "datasift/features/owners-and-phonebook/how-to-update-owner-information.md"),
        ("how to connect google calendar", "datasift/features/tasks-and-appointments/google-calendar-integration.md"),
        ("visual distress score", "datasift/features/ai-scores/visual-distress-score.md"),
    ):
        if page not in [hit["path"] for hit in brain.search(question)]:
            problem(f"brain_search for {question!r} should find {page}")
    for question, page in (
        ("Does viewing a record in SiftMap use property usage?", "datasift/features/credits-and-usage/index.md"),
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

    class Fake(lib.Account):
        broke = False

        def _call(self, method, path, *, body=None, params=None, base="api", as_get=False, pace=True):
            sent.append(("GET" if as_get else method, path, body))
            if path.endswith("/compile/"):
                return {"query": body["filters"]}
            if method == "GET" and "/custom-fields/" in path:
                return {"count": 1, "results": [{"uuid": uid, "id": 1, "label": "Notice", "field_type": "text"}]}
            if path.endswith("/property-usage/view/"):
                return {"out_of_usage": self.broke}
            row = {"uuid": uid, "title": "Hot", "property_usage": {"credits_enabled": True, "usage_state": "normal"}, "type": "properties", "properties_count": "7",
                   "filters": {"must": {"skiptraced": 0}}, "filter_data": {"filters": {"beds_min": 3}}, "columns": [{"uuid": uid, "title": "New"}]}
            return {"count": 10 if as_get else 99 if path.endswith("/property/") else 1, "results": [row], **row}

        def request(self, path, *, method="GET", body=None, params=None, method_override=None, timeout=20.0):
            return self._call(
                "GET" if method_override == "GET" else method,
                path,
                body=body,
                params=params,
                as_get=bool(method_override),
            )

    values = {"preset": "Hot", "folder": "Hot", "list": "Hot", "tag": uid, "record": uid, "records": uid, "address": "1 Main",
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
            extra = {"title": "x"} if name == "update-filter-preset" else {}
            plan = fake.run(name, {**{k: values.get(k, uid) for k in spec["required"]}, **extra})
        except Exception as e:  # noqa: BLE001
            problem(f"clients/datasift_account.py: {name} does not run: {type(e).__name__}: {e}")
            continue
        for method, path, body in sent:
            dry = path in reads and isinstance(body, dict) and body.get("dry_run") is True
            if method != "GET" and path not in lib.READ_POSTS and not dry:
                problem(f"clients/datasift_account.py: {name} sent {method} {path} without commit")
        if isinstance(plan, dict) and "risk" in plan:
            path = str(plan["path"]).replace("https://map.reisift.io", "").replace("(each)", uid)
            if not lib.find_operation(plan["method"], path):
                problem(f"clients/datasift_account.py: {name} writes to {path}, which DataSift does not publish")
            if plan["method"] == "DELETE" and not plan.get("confirm_code"):
                problem(f"clients/datasift_account.py: {name} deletes without a confirm code")

    if fake.run("preset-count", {"preset": "hot"}).get("count") != 10:
        problem("clients/datasift_account.py: preset-count did not return the filtered count")
    for name, args in (
        ("delete-list", {"list": "Hot"}),
        ("skip-trace", {"filters": {"any_lists": ["Hot"]}}),
        ("add-from-map", {"ids": "1"}),
        ("map-detail", {"property_id": "5"}),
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

    # The model cannot preview and confirm in the same turn.
    # Adapter resolves skills_dir/<skill>/… — category folder acts as that parent.
    class Stub:
        skills_dir = account_dir.parent

    tool = chat_skills._account_ops(Stub())  # type: ignore[arg-type]
    real, lib.Account = lib.Account, Fake
    try:
        ask = {"action": "delete-list", "args": {"list": uid}}
        code = tool.run(ask)["result"]["confirm_code"]
        if tool.run({**ask, "commit": True, "confirm": code}).get("ok"):
            problem("app/skills.py: Quinn confirmed a delete in the same turn it was previewed")
        if not chat_skills._account_ops(Stub()).run({**ask, "commit": True, "confirm": code}).get("ok"):  # type: ignore[arg-type]
            problem("app/skills.py: the operator's confirm code did not work on the next turn")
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
    from app.runner import _OPERATOR_VOICE, _SPOKEN_FLOW, operator_schemas, voice_messages
    from app.registry import load_agents as _load

    if not _line_open("Is 110 Hawkins Road inside of our"):
        problem("app/discord_gateway.py: a line that stops on 'our' is still open")
    if _line_open("Is 110 Hawkins Road inside of our account"):
        problem("app/discord_gateway.py: a finished question is a turn")
    if "finish the thought" not in _SPOKEN_FLOW:
        problem("app/runner.py: spoken turns should not tell him to finish the thought")
    _agents = _load()
    for _name, _mode in (
        ("roma", "operator"),
        ("atlas", "operator"),
        ("diggs", "operator"),
        ("quinn", "operator"),
        ("reed", "operator"),
        ("reed", "training"),
        ("reed", "seller"),
    ):
        _system, _ = voice_messages(_agents[_name], "what do you think about that", "1", mode=_mode)
        if _SPOKEN_FLOW not in _system:
            problem(f"app/runner.py: {_name} {_mode} voice is missing the shared turn-taking")

    schemas = operator_schemas([])
    if not any(s.get("name") == "web_search" and s.get("type") == "web_search_20250305" for s in schemas):
        problem("app/runner.py: an operator turn should be able to look a market up")
    if "web_search" not in _OPERATOR_VOICE or "Do not call tools" in _OPERATOR_VOICE:
        problem("app/runner.py: operator voice should reason, look up, and run a skill when asked")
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
    from app.runner import heard_for_voice

    if heard_for_voice("Is 110 Hawkins Road in our county?") != "Is 110 Hawkins Road in our account?":
        problem("app/runner.py: 'in our county' from the ear should be read as account")
    if heard_for_voice("what do you think about the Citrus County market") != "what do you think about the Citrus County market":
        problem("app/runner.py: a named county should stay a county")


def check_image() -> None:
    """Fly only has what the Dockerfile copies. The brain has to be in the image."""
    text = (REPO / "Dockerfile").read_text(encoding="utf-8")
    if "COPY brain/" not in text:
        problem("Dockerfile does not copy brain/ into the image, so deployed agents have an empty brain")
    if "channels.yaml" not in text:
        problem("Dockerfile does not copy channels.yaml")
    if "ffmpeg" not in text:
        problem("Dockerfile does not install ffmpeg, so a voice channel cannot play audio")


def main() -> int:
    from app.registry import load_agents

    check_imports()
    agents = load_agents()
    if not agents:
        problem("no agents found in agents/*/agent.yaml")
    check_skills(agents)
    check_skill_scripts()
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
    check_voice()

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
