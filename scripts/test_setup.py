"""Setup tests: the install files, the verifier, text chat without voice, and the cloud's database rule.

    python scripts/test_setup.py

Offline: no keys, no messages, no real database. Blocked and missing packages are simulated, so nothing
here changes the computer. scripts/test_shared_work.py Postgres covers a real database.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ.setdefault("MEMORY_BUS", "1")

import catalog_doctor  # noqa: E402
import verify_setup  # noqa: E402

from app import bus, config, database_url, packages, registry  # noqa: E402

SECRET = "hunter2secret"
THREAD = "/threads/00000000-0000-0000-0000-000000000123"
FULL_VOICE = all(importlib.util.find_spec(name) for name in ("davey", "nacl", "websockets"))
DATABASE = ("psycopg", "psycopg_pool")
# Loaded by Python before anything else, so even a built-in audioop can be "blocked".
# "davey:OSError" breaks a package with that error instead. "voice-hook" is a changed Discord library.
BLOCKER = '''
import builtins, importlib.abc, os, sys
blocked = dict(item.partition(":")[::2] for item in os.environ.get("TEST_BLOCKED", "").split(",") if item)
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name in blocked:
            kind = getattr(builtins, blocked[name] or "ImportError")
            raise kind(f"DLL load failed while importing {name}: An Application Control policy has blocked this file."
                       if kind is ImportError else os.environ.get("TEST_MESSAGE", "broken"))
        if name == "app.discord_audio" and "voice-hook" in blocked:
            import discord.voice_state
            del discord.voice_state.VoiceConnectionState._execute_transition
        if name in os.environ.get("TEST_MISSING", "").split(","):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
sys.meta_path.insert(0, Block())
'''
# Step 5 of STARTER_PROMPT.md, with nothing real to connect to: which parts does that one command run?
STARTER_COMMAND = '''
from unittest.mock import patch
from app import gateway
with (patch.object(gateway.bus, "wait_until_ready"), patch.object(gateway, "_start_inprocess_dispatcher") as work,
      patch.object(gateway, "_platform") as chat):
    chat.return_value.ready.return_value = None
    gateway.main()
print("CHAT", chat.return_value.run.called, "WORK", work.called)
'''

HELLO = '''
import asyncio, os, sys
from types import SimpleNamespace as Fake
from app import discord_gateway as gateway
import discord
from app import bus, chat, dispatcher, hello
said = []
def post(channel, text, *args, agent="", **kwargs):
    said.append((agent, text))
    return True
chat.post = post
chat.post_message = lambda channel, text, **kwargs: post(channel, text, **kwargs) and str(len(said))
chat.receipt = lambda *args, **kwargs: None
async def invite():
    async def send(text):
        print("INVITED", text)
    person = Fake(id=7, bot=False, voice=Fake(channel=Fake(id=9)))
    from app import config
    first = config.DISCORD_AGENTS[0]
    bot = gateway.AgentBot(first, intents=discord.Intents.default())
    await bot.on_message(Fake(id=1, author=person, guild=object(), webhook_id=None, content="join me on voice",
                              mentions=[], channel=Fake(id=5, name=first, send=send), reference=None))
async def main():
    gateway._prepare_voice()
    await invite()
    hello.start_meet_the_team("123456789012345678", None)
    work = asyncio.create_task(dispatcher.main())
    for _ in range(240):
        await asyncio.sleep(0.25)
        if work.done() or any("Meet the team \\u2014 complete" in text for _, text in said):
            break
    print("SAID", *dict.fromkeys(agent for agent, _ in said))
    print("LOADED", *(name for name in ("psycopg", "psycopg_pool") if name in sys.modules), flush=True)
    os._exit(0)
asyncio.run(main())
'''
NO_VOICE = '''
from app import discord_gateway as gateway
print("OFF", gateway.VOICE_OFF)
print("HELP", gateway._voice_help(gateway.config.DISCORD_AGENTS[0]))
gateway._prepare_voice()
'''
HEALTH = '''
from fastapi.testclient import TestClient
from app import main
with TestClient(main.app) as client:
    reply = client.get("/health")
    print("STATUS", reply.status_code, reply.json()["ok"], reply.json()["storage_problem"])
    reply = client.get("/threads/00000000-0000-0000-0000-000000000123")
    print("THREAD", reply.status_code, reply.json())
'''


class Fresh(unittest.TestCase):
    """Runs code in a new Python, with chosen packages blocked or missing."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.folder / "sitecustomize.py").write_text(BLOCKER, encoding="utf-8")

    def env(self, blocked=(), missing=(), **settings):
        drop = ("DATABASE_URL", "FLY_MACHINE_ID", "FLY_PROCESS_GROUP", "CHAT_AGENT", "MEMORY_BUS")
        env = {k: v for k, v in os.environ.items() if k not in drop}
        return {**env, "PYTHONPATH": os.pathsep.join((str(self.folder), str(ROOT))), "PYTHON_DOTENV_DISABLED": "1",
                "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1", "TEST_BLOCKED": ",".join(blocked),
                "TEST_MISSING": ",".join(missing), **settings}

    def python(self, *args, blocked=(), missing=(), **settings):
        ran = subprocess.run([sys.executable, *args], cwd=ROOT, env=self.env(blocked, missing, **settings), timeout=180,
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        return ran.returncode, ran.stdout + ran.stderr


class InstallFiles(unittest.TestCase):
    @staticmethod
    def names(file):
        rows = [row.split("#")[0].strip() for row in (ROOT / file).read_text(encoding="utf-8").splitlines()]
        return {re.split(r"[\[<>=!~; ]", row)[0].lower().replace("_", "-").replace(".", "-"): row
                for row in rows if row and not row.startswith("-")}

    def pips(self, group):
        return {pip.lower().replace("_", "-").replace(".", "-") for pip in group.values()}

    def test_the_beginner_file_has_text_chat_and_nothing_optional(self):
        core = self.names("requirements.txt")
        self.assertLessEqual(self.pips(packages.LOCAL) | self.pips(packages.WEB), set(core))
        self.assertFalse(set(core) & (self.pips(packages.CLOUD) | self.pips(packages.VOICE)))
        self.assertNotIn("[", core["discord-py"])

    def test_the_add_ons_build_on_it(self):
        for file, wanted in (("requirements-voice.txt", {"davey", "discord-ext-voice-recv", "pynacl", "websockets"}),
                             ("requirements-cloud.txt", {"psycopg"})):
            self.assertIn("-r requirements.txt", (ROOT / file).read_text(encoding="utf-8"))
            self.assertLessEqual(wanted, set(self.names(file)))
        self.assertIn("[voice]", self.names("requirements-voice.txt")["discord-py"])
        self.assertIn("[binary,pool]", self.names("requirements-cloud.txt")["psycopg"])

    def test_every_package_has_one_tested_version(self):
        self.assertIn("-c constraints.txt", (ROOT / "requirements.txt").read_text(encoding="utf-8"))
        pins = self.names("constraints.txt")
        self.assertTrue(all("==" in row for row in pins.values()))
        wanted = set().union(*(self.names(f"requirements{part}.txt") for part in ("", "-voice", "-cloud")))
        everything = {**packages.LOCAL, **packages.WEB, **packages.VOICE, **packages.CLOUD}
        self.assertLessEqual(wanted | self.pips(everything) | {"psycopg-binary"}, set(pins))

    def test_the_cloud_image_requires_the_database_but_not_voice(self):
        image = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY requirements*.txt constraints.txt", image)
        self.assertRegex(image, r"-r requirements-cloud\.txt\n")
        self.assertRegex(image, r"-r requirements-voice\.txt \\\n\s+\|\| echo")
        self.assertIn("RUN python scripts/verify_setup.py --image", image)

    def test_the_starter_prompt_checks_setup_first_and_leaves_the_cloud_for_later(self):
        text = (ROOT / "STARTER_PROMPT.md").read_text(encoding="utf-8")
        before, after = text.split("\n11. ", 1)
        self.assertIn("scripts/verify_setup.py", before)
        self.assertIn("Installed on this computer: YES", before)
        self.assertIn("Ready for local operation: YES", before)
        self.assertIn("That means MEMORY_BUS=1", before)
        self.assertLess(before.index("verify_setup.py --launch"), before.index("python -m app.gateway. Tell me"))
        for later in ("requirements-cloud", "requirements-voice", "--cloud", "psycopg"):
            self.assertNotIn(later, before)
        self.assertIn("scripts/verify_setup.py --cloud", after)


class Verifier(Fresh):
    def test_text_chat_is_ready_without_voice_or_a_database(self):
        code, out = self.python("scripts/verify_setup.py", missing=(*DATABASE, *packages.VOICE))
        self.assertEqual(code, 0, out)
        self.assertIn("Installed on this computer: YES", out)
        self.assertIn("Ready for local operation:  not checked", out)  # packages alone don't prove it
        for agent in registry.load_agents().values():
            self.assertIn(agent.label, out)
        self.assertNotIn("psycopg", out)
        self.assertIn("a later step", out)

    def test_a_blocked_database_driver_matters_only_to_the_cloud(self):
        code, out = self.python("scripts/verify_setup.py", blocked=DATABASE)
        self.assertEqual(code, 0, out)
        code, out = self.python("scripts/verify_setup.py", "--image", blocked=DATABASE)
        self.assertEqual(code, 1, out)
        self.assertIn("psycopg is installed, but Windows blocked one of its files", out)
        self.assertIn("Ready for the cloud:        NO", out)

    def test_blocked_voice_is_reported_and_only_fails_when_asked_for(self):
        code, out = self.python("scripts/verify_setup.py", blocked=("davey",))
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"PROBLEM davey is installed, but Windows blocked")
        self.assertIn("Text chat still works", out)
        self.assertEqual(self.python("scripts/verify_setup.py", "--voice", blocked=("davey",))[0], 1)

    def test_voice_is_ready_only_when_its_real_start_up_works(self):
        for broken in ("websockets.asyncio.client", "voice-hook"):
            with self.subTest(broken=broken):
                code, out = self.python("scripts/verify_setup.py", blocked=(broken,))
                self.assertEqual(code, 0, out)
                self.assertNotRegex(out, r"Voice \(optional\):\s+ready")
                self.assertEqual("Discord voice doesn't start" in out, FULL_VOICE, out)
                self.assertEqual(self.python("scripts/verify_setup.py", "--voice", blocked=(broken,))[0], 1)
        code, out = self.python("scripts/verify_setup.py", "--voice")
        self.assertEqual(code == 0 and "Discord voice starts" in out, FULL_VOICE, out)

    def test_an_empty_roster_is_not_ready(self):
        for flags in ((), ("--launch",)):
            code, out = self.python("scripts/verify_setup.py", *flags, AGENTS_DIR=SECRET)
            self.assertEqual(code, 1, out)
            self.assertIn("no employees found", out)
            self.assertIn("AGENTS_DIR", out)
            self.assertNotIn(SECRET, out)

    def test_launch_catches_settings_the_package_check_does_not(self):
        token = {"CHAT_PLATFORM": "discord", f"DISCORD_BOT_TOKEN_{config.DISCORD_AGENTS[0].upper()}": SECRET}
        cases = (
            ({"MEMORY_BUS": "1", **token}, 0, "chat has a token to connect with"),
            ({"MEMORY_BUS": "0", **token}, 1, "DATABASE_URL is empty"),
            ({"MEMORY_BUS": "1", **token, f"DISCORD_BOT_TOKEN_{config.DISCORD_AGENTS[0].upper()}": ""}, 1, "no Discord bot tokens"),
            ({"MEMORY_BUS": "1", **token, "CHAT_PLATFORM": SECRET}, 1, "CHAT_PLATFORM must be discord or slack"),
        )
        for settings, expected, says in cases:
            with self.subTest(says=says):
                code, out = self.python("scripts/verify_setup.py", "--launch", **settings)
                self.assertEqual(code, expected, out)
                self.assertIn(says, out)
                self.assertIn(f"Ready for local operation:  {'NO' if expected else 'YES'}", out)
                self.assertNotIn(SECRET, out)
        # Before .env exists, the package check still passes with the same broken setting.
        self.assertEqual(self.python("scripts/verify_setup.py", MEMORY_BUS="0")[0], 0)

    def test_ready_locally_means_the_starter_command_does_the_work(self):
        settings = {"CHAT_PLATFORM": "discord", **{f"DISCORD_BOT_TOKEN_{name.upper()}": SECRET for name in config.DISCORD_AGENTS}}
        url = f"postgresql://example:{SECRET}@db.invalid:5432/postgres"
        for memory, address, runs_work in (("1", url, True), ("1", "", True), ("0", "", False), ("0", url, False), ("", url, False)):
            with self.subTest(memory=memory, address=bool(address)):
                env = {**settings, "MEMORY_BUS": memory, "DATABASE_URL": address}
                code, ran = self.python("-c", STARTER_COMMAND, **env)
                self.assertEqual(code, 0, ran)
                self.assertIn(f"CHAT True WORK {runs_work}", ran)
                code, out = self.python("scripts/verify_setup.py", "--launch", **env)
                self.assertEqual(code == 0, runs_work, out)
                self.assertEqual("Ready for local operation:  YES" in out, runs_work, out)
                self.assertEqual("python -m app.gateway runs everything" in out, runs_work, out)
                self.assertEqual("Set MEMORY_BUS=1" in out and "python -m app.dispatcher" in out, not runs_work, out)
                self.assertNotIn(SECRET, out)
                self.assertNotIn("db.invalid", out)
                self.assertEqual(self.python("scripts/verify_setup.py", **env)[0], 0)  # packages only: no settings needed

    def test_the_image_check_needs_no_secrets_and_tolerates_broken_voice(self):
        for name in DATABASE:  # stand-ins, so this also runs on a text-only computer
            (self.folder / name).mkdir()
            (self.folder / name / "__init__.py").write_text("", encoding="utf-8")
        for broken in ((), ("websockets.asyncio.client",)):
            code, out = self.python("scripts/verify_setup.py", "--image", blocked=broken, MEMORY_BUS="0")
            self.assertEqual(code, 0, out)
            self.assertIn("Ready for the cloud:        YES", out)

    def test_a_startup_failure_never_repeats_a_value(self):
        code, out = self.python("scripts/verify_setup.py", OPENROUTER_REASONING_TOKENS=SECRET)
        self.assertEqual(code, 1, out)
        self.assertIn("OPENROUTER_REASONING_TOKENS isn't a number", out)
        self.assertNotIn(SECRET, out)
        for kind in ("RuntimeError", "ValueError", "SystemExit"):
            with self.subTest(kind=kind):
                code, out = self.python("scripts/verify_setup.py", "--launch", blocked=(f"app.hello:{kind}",), TEST_MESSAGE=SECRET)
                self.assertEqual(code, 1, out)
                self.assertIn(f"the team's code doesn't start: {kind}", out)
                self.assertNotIn(SECRET, out)

    def test_a_required_package_fails_and_never_suggests_turning_security_off(self):
        code, out = self.python("scripts/verify_setup.py", blocked=("yaml",))
        self.assertEqual(code, 1, out)
        self.assertIn("pyyaml is installed, but Windows blocked", out)
        self.assertIn("Leave Windows security on", out)
        code, out = self.python("scripts/verify_setup.py", missing=("httpx",))
        self.assertEqual(code, 1, out)
        self.assertIn("httpx isn't installed", out)
        self.assertIn("pip install -r requirements.txt", out)


BASE = f"postgresql://example:{SECRET}@db.invalid:5432/postgres"


class AddressShape(unittest.TestCase):
    GOOD = (
        "postgresql://postgres:p%40ss%2Fw%25rd@db.abcdefgh.supabase.co:5432/postgres",
        "postgresql://postgres.abcdefgh:p%3Aw@aws-0-us-east-1.pooler.supabase.com:6543/postgres?sslmode=require",
        "postgres://postgres.abcdefgh:p#w?d:x@aws-1-us-west-2.pooler.supabase.com:6543/postgres",
        "postgresql://u:p@[2001:db8::1]:5432/postgres",
        "postgresql://u:p@one.example:5432,two.example:5433/x",
        "postgresql://example@127.0.0.1:1/db",
        f"{BASE}?sslmode=require", f"{BASE}?", f"{BASE}?sslmode=require&", f"{BASE}?ssl=true", f"{BASE}?%73slmode=require",
        f"{BASE}?connect_timeout=5&application_name=a?b%26c%3Dd&options=-csearch_path%3Dteam",
        f"{BASE}?port=6543", f"{BASE}?port=%36543", f"{BASE}?port=abc&port=6543", f"{BASE}?port=",
        f"{BASE}?host=other.invalid", f"{BASE}?host=2001:db8::1", f"{BASE}?hostaddr=127.0.0.1", f"{BASE}?host=%2Fvar%2Frun",
        "postgresql:///postgres?host=db.invalid&port=6543", "postgresql://?hostaddr=127.0.0.1",
        "postgresql://u:p@:6543/x?host=db.invalid", "postgresql://u:p@db.invalid:%36543/x",
        "postgresql://u:p@one.example,two.example:5433/x", "postgresql://u:p@one.example,two.example/x?port=6543",
        "postgresql:///x?host=one.example,two.example&port=5432,5433",
    )
    BAD = {
        "": "is empty", "postgresql://": "no server address", "postgresql:///postgres": "no server address",
        f"postgresql://u:{SECRET}@/postgres": "no server address", f"postgresql://u:{SECRET}%ZZ@h.example/x": "valid code",
        f"postgresql://u:{SECRET}%4@h.example/x": "valid code", f"postgresql://u:{SECRET}%00@h.example/x": "valid code",
        f"postgresql://u:{SECRET}@h.example:abc/x": "port", f"postgresql://u:{SECRET}@h.example:0/x": "port",
        f"postgresql://u:{SECRET}@h.example:65536/x": "port", f"postgresql://u:{SECRET}@h.example:5432x/x": "port",
        f"postgresql://u:a@{SECRET}@h.example/x": "splits the address", f"postgresql://u:1/{SECRET}@h.example/x": "splits the address",
        f"postgresql://u:{SECRET} x@h.example/x": "space", f"https://{SECRET}.supabase.co": "start with postgresql://",
        "postgresql://postgres:[YOUR-PASSWORD]@db.example:5432/postgres": "[YOUR-PASSWORD]",
        f"postgresql://postgres:[{SECRET}]@db.example:5432/postgres": "square brackets",
        f"{BASE}?sslmode": "name=value", f"{BASE}?{SECRET}": "name=value", f"{BASE}?&sslmode=require": "name=value",
        f"{BASE}?sslmode=require&&port=1": "name=value", f"{BASE}?options=-c{SECRET}=1": "name=value",
        f"{BASE}?sslmod=require": "can't use", f"{BASE}?{SECRET}=1": "can't use", f"{BASE}?SSLMODE=require": "can't use",
        f"{BASE}?ssl=false": "can't use", f"{BASE}?=x": "can't use", f"{BASE}?service={SECRET}": "can't use",
        f"{BASE}?replication=database": "can't use", f"{BASE}?sslmode={SECRET}": "isn't one Postgres knows",
        f"{BASE}?sslmode=": "isn't one Postgres knows", f"{BASE}?sslmode=require%ZZ": "valid code",
        f"{BASE}?port=abc": "port", f"{BASE}?port=65536": "port", f"{BASE}?port=0": "port", f"{BASE}?port=-1": "port",
        f"{BASE}?port=%61bc": "port", f"{BASE}?port=6543&port={SECRET}": "port", f"{BASE}?port=1,2": "different number",
        f"{BASE}?host=one.example,two.example&port=1,2,3": "different number",
        f"{BASE}?host=": "no server address", "postgresql:///x?host=&port=6543": "no server address",
        f"{BASE}?host={SECRET}%20x": "isn't valid", f"{BASE}?host=h.example:5432": "isn't valid",
        f"{BASE}?hostaddr=h.example": "isn't valid", "postgresql:///x?host=h.example&port=abc": "port",
        "postgresql://u:p@[2001:db8::zz]/x": "isn't valid", "postgresql://u:p@[::1]x/x": "isn't valid",
        "postgresql://u:p@one.example,/x": "isn't valid",
    }

    def cloud(self, url):
        said = io.StringIO()
        with (patch.object(verify_setup, "fly_ok", return_value=True), redirect_stdout(said),
              patch.object(verify_setup.tomllib, "loads", return_value={"app": "sample-team"}),
              patch.object(catalog_doctor, "load_env", return_value={"DATABASE_URL": url})):
            return verify_setup.cloud(), said.getvalue()

    def test_the_cloud_check_reads_the_address_without_a_driver_or_repeating_it(self):
        with patch.dict(sys.modules, dict.fromkeys(DATABASE)):
            for url in self.GOOD:
                with self.subTest(url=url.replace(SECRET, "x")):
                    ready, said = self.cloud(url)
                    self.assertTrue(ready, said)
                    self.assertNotRegex(said, rf"{SECRET}|supabase\.c|\.invalid|\.example")
            for url, why in self.BAD.items():
                with self.subTest(url=url.replace(SECRET, "x")):
                    ready, said = self.cloud(url)
                    self.assertFalse(ready)
                    self.assertIn(why, said)
                    self.assertNotRegex(said, rf"{SECRET}|\.invalid|\.example")

    def test_the_cloud_gate_gives_the_same_answer(self):
        self.enterContext(patch.object(config, "DATABASE_REQUIRED", True))
        self.enterContext(patch.object(config, "MEMORY_BUS", False))
        for url, why in self.BAD.items():
            with self.subTest(url=url.replace(SECRET, "x")), patch.object(config, "DATABASE_URL", url):
                said = bus.storage_problem()
                self.assertIn(why, said)
                self.assertNotRegex(said, rf"{SECRET}|\.invalid|\.example")
        driver = types.SimpleNamespace(conninfo=types.SimpleNamespace(conninfo_to_dict=lambda _: {}))
        real = importlib.util.find_spec("psycopg") is not None  # the full install also asks Postgres's own parser
        with contextlib.nullcontext() if real else patch.object(bus, "_driver", return_value=driver):
            for url in self.GOOD:
                with self.subTest(url=url.replace(SECRET, "x")), patch.object(config, "DATABASE_URL", url):
                    self.assertEqual(bus._dsn(), url)
        if real:
            from psycopg import pq

            known = {option.keyword.decode() for option in pq.Conninfo.get_defaults()}
            self.assertLessEqual(database_url.OPTIONS | database_url.EXCLUDED, known)


    def test_the_keyword_form_follows_the_same_rules(self):
        base = f"host=db.invalid port=6543 user=example password={SECRET} dbname=postgres"
        good = (base, f"{base} application_name='demo://x'", f"{base} options='-csearch_path=team -cwork_mem=4MB'", f"{base} sslmode=require",
                f"password='{SECRET}://a=b' host = db.invalid", "dbname=postgres user=example", f"{base} application_name='service=x replication=y'")
        bad = {f"{base} service=fixture": "service or replication", f"{base} replication=database": "service or replication",
               f"service='fixture' {base}": "service or replication", f"{base} replication = 'database'": "service or replication",
               f"{base} sslmode={SECRET}": "isn't one Postgres knows", f"{base} port=65536": "isn't valid", f"{base} port=1,2": "different number",
               f"https://db.invalid/?key={SECRET}": "start with postgresql://", f"x://{SECRET} host=db.invalid": "start with postgresql://"}
        fake = types.SimpleNamespace(conninfo=types.SimpleNamespace(
            conninfo_to_dict=lambda dsn: dict(part.split("=", 1) for part in shlex.split(re.sub(r"\s*=\s*", "=", dsn)))))
        real = importlib.util.find_spec("psycopg") is not None
        self.enterContext(patch.multiple(config, DATABASE_REQUIRED=True, MEMORY_BUS=False))
        self.enterContext(patch.multiple(bus, _pool=None, _pool_url=""))
        connect = self.enterContext(patch("psycopg.connect")) if real else Mock()
        if not real:
            self.enterContext(patch.object(bus, "_driver", return_value=fake))
        for dsn in good:
            with self.subTest(dsn=dsn.replace(SECRET, "x")), patch.object(config, "DATABASE_URL", dsn):
                self.assertEqual(bus._dsn(), dsn)
        for dsn, why in bad.items():
            with self.subTest(dsn=dsn.replace(SECRET, "x")), patch.object(config, "DATABASE_URL", dsn):
                for attempt in (bus._dsn, bus._pg, bus._connection):
                    with self.assertRaises(bus.StorageUnavailable) as stopped:
                        attempt()
                    self.assertIn(why, str(stopped.exception))
                    self.assertNotRegex(str(stopped.exception), rf"{SECRET}|fixture|\.invalid")
                self.assertIsNone(bus._pool)
        connect.assert_not_called()
        # The check before a deploy has no driver, so it asks for the address form instead of guessing.
        ready, said = self.cloud(base)
        self.assertFalse(ready)
        self.assertIn("Use the postgresql:// form", said)
        self.assertNotRegex(said, rf"{SECRET}|\.invalid")


class TextChat(Fresh):
    def hello(self, *blocked):
        code, out = self.python("-c", HELLO, blocked=blocked, MEMORY_BUS="1")
        self.assertEqual(code, 0, out)
        self.assertEqual(set(re.search(r"^SAID (.*)$", out, re.M)[1].split()), set(config.DISCORD_AGENTS), out)
        return out

    def test_hello_world_reaches_everyone_with_voice_and_database_blocked(self):
        out = self.hello(*DATABASE, *packages.VOICE)
        self.assertRegex(out, r"(?m)^LOADED\s*$")
        self.assertIn("INVITED Voice isn't available where I'm running. Text still works here.", out)

    def test_a_broken_voice_file_of_any_kind_leaves_text_working_and_keeps_the_reason(self):
        for broken, why in (("davey:OSError", "davey is installed, but doesn't load (OSError)"),
                            ("nacl._sodium:RuntimeError", "PyNaCl is installed, but doesn't load (RuntimeError)"),
                            ("audioop:OSError", "audioop-lts is installed, but doesn't load (OSError)")):
            with self.subTest(broken=broken):
                out = self.hello(broken)
                self.assertIn("INVITED Voice isn't available where I'm running.", out)
                if FULL_VOICE or broken.startswith("audioop"):  # text-only: a package that isn't there is named first
                    self.assertIn(f"voice is off: {why}", out)

    def test_an_error_in_discord_itself_is_not_hidden(self):
        code, out = self.python("-c", "import app.discord_gateway", blocked=("discord.client:RuntimeError",), TEST_MESSAGE="core problem")
        self.assertNotEqual(code, 0)
        self.assertIn("RuntimeError: core problem", out)

    def test_any_one_broken_voice_package_leaves_text_working(self):
        for module, package in packages.VOICE.items():
            for how in ("blocked", "missing"):
                with self.subTest(package=package, how=how):
                    code, out = self.python("-c", NO_VOICE, **{how: (module,)}, MEMORY_BUS="1")
                    self.assertEqual(code, 0, out)
                    self.assertRegex(out, r"(?m)^OFF \S")
                    self.assertIn("HELP Voice isn't available where I'm running. Text still works here.", out)
                    self.assertIn("voice is off", out)

    def test_a_changed_voice_library_turns_voice_off_instead_of_stopping_chat(self):
        code, out = self.python("-c", "from app import discord_gateway as g\ng.VOICE_OFF = ''\n"
                                "def broken(): raise AttributeError('moved')\ng._wire_dave = broken\ng._prepare_voice()\nprint('OFF', g.VOICE_OFF)",
                                MEMORY_BUS="1")
        self.assertEqual(code, 0, out)
        self.assertIn("OFF the voice setup failed (AttributeError)", out)

    def test_an_unreadable_env_file_is_said_out_loud(self):
        folder = Path(self.folder)
        with patch.dict(sys.modules, {"dotenv": None}):
            self.assertEqual(config._read_env(folder), "")
            (folder / ".env").write_text("X=1", encoding="utf-8")
            self.assertIn(".env was not read", config._read_env(folder))
        wrong = UnicodeDecodeError("utf-8", SECRET.encode(), 0, 1, "bad")
        with patch.dict(sys.modules, {"dotenv": types.SimpleNamespace(load_dotenv=lambda: (_ for _ in ()).throw(wrong))}):
            said = config._read_env(folder)
        self.assertIn("UTF-8", said)
        self.assertNotIn(SECRET, said)


class Refused(Exception):
    """What the driver raises when a connection fails."""


Refused.__name__ = "OperationalError"


class Database:
    """Answers the readiness check like Postgres would. `stall` holds every answer until it's set.

    `policies` is what _POLICIES finds on every table for this user: (cmd, permissive, existing, saved).
    None means row security doesn't apply to them. `tasks` replaces it for that one table.
    """

    def __init__(self, *, read_only="off", missing=(), denied=(), policies=None, tasks=None, stall=None):
        self.settings = {"read_only": read_only}
        self.stall = stall
        rules = {table: policies for table in bus._USES} | ({"tasks": tasks} if tasks is not None else {})
        self.policies = [
            dict(zip(("name", "cmd", "permissive", "existing", "saved"), (table, *rule), strict=True))
            for table, found in rules.items() if found is not None for rule in found or [(None, None, "unsure", "unsure")]
        ]
        self.columns = [
            {"name": table, "col": col, "numbered": True,
             **{verb: (table, verb) not in denied for verb in ("SELECT", "INSERT", "UPDATE")}}
            for table, verbs in bus._USES.items() for col in sorted({c for cols in verbs.values() for c in cols.split()})
            if f"{table}.{col}" not in missing and table not in missing
        ]
        self.asked = []

    @property
    def wrote(self):
        return [sql for sql in self.asked if not re.match(r"\s*select\b", sql) or re.search(r"(?i)\b(insert into|nextval|for update)\b", sql)]

    def execute(self, sql, *args):
        self.asked.append(sql)
        if self.stall:
            self.stall.wait(20)
        rows = []
        if "transaction_read_only" in sql:
            rows = [self.settings]
        elif "pg_attribute" in sql:
            rows = self.columns
        elif "row_security_active" in sql:
            rows = self.policies
        return types.SimpleNamespace(fetchone=lambda: rows[0], fetchall=lambda: rows)

    def wait(self, gen, **_):
        raise AssertionError("not used offline")

    def close(self):
        pass


def required(case):
    """This process acts like a cloud machine whose driver and address are fine."""
    case.enterContext(patch.multiple(config, DATABASE_REQUIRED=True, MEMORY_BUS=False))
    case.enterContext(patch.object(bus, "_dsn", return_value="offline"))
    case.enterContext(patch.object(bus, "_driver", return_value=types.SimpleNamespace(OperationalError=Refused, InterfaceError=Refused)))
    case.enterContext(patch.multiple(bus, _status=(0.0, ""), _check=None))
    case.enterContext(redirect_stdout(io.StringIO()))


OPEN = [("*", True, "yes", "yes")]  # create policy ... using (true) with check (true)


class ReadinessGate(unittest.TestCase):
    """The same check decides for the web page, the worker and chat."""

    def test_row_policies_combine_the_way_postgres_does(self):
        allow, deny, unsure = OPEN[0], ("*", True, "no", "no"), ("*", True, "unsure", "unsure")
        split = [("r", True, "yes", "yes"), ("a", True, "no", "yes"), ("w", True, "yes", "yes")]
        cases = (  # policies, then the answer for SELECT, INSERT, UPDATE
            ([], "no", "no", "no"), ([allow], "yes", "yes", "yes"), ([deny, allow], "yes", "yes", "yes"),
            ([unsure, allow], "yes", "yes", "yes"), ([unsure, deny], "unsure", "unsure", "unsure"),
            (split, "yes", "yes", "yes"), (split[:2], "yes", "yes", "no"),
            ([("*", True, "yes", "no")], "yes", "no", "no"), ([("*", True, "no", "yes")], "no", "yes", "no"),
            ([("*", False, "yes", "yes")], "no", "no", "no"),  # a restrictive policy alone allows nothing
            ([allow, ("*", False, "yes", "yes")], "yes", "yes", "yes"), ([allow, ("a", False, "yes", "no")], "yes", "no", "yes"),
            ([allow, ("w", False, "unsure", "yes")], "yes", "yes", "unsure"),
            ([unsure, ("*", False, "no", "no")], "no", "no", "no"),
        )
        for policies, *expected in cases:
            rows = [dict(zip(("cmd", "permissive", "existing", "saved"), p, strict=True)) for p in policies]
            with self.subTest(policies=policies):
                self.assertEqual([bus._policy_answer(rows, verb) for verb in ("SELECT", "INSERT", "UPDATE")], expected)

    def setUp(self):
        from fastapi.testclient import TestClient

        from app import main

        required(self)
        self.client = TestClient(main.app, raise_server_exceptions=False)

    def test_each_kind_of_unusable_database_holds_all_three_until_it_is_fixed(self):
        cases = {
            "read-only": Database(read_only="on"),
            "tasks.available_at": Database(missing=("tasks.available_at",)),
            "events.detail": Database(missing=("events.detail",)),
            "kv_state.value": Database(missing=("kv_state.value",)),
            "Missing: events": Database(missing=("events",)),
            "can't read and write": Database(denied=(("tasks", "UPDATE"),)),
            "read and write the team's tables": Database(denied=(("events", "INSERT"),)),
            "If you made this user yourself": Database(denied=(("kv_state", "SELECT"),)),
            "stop this user": Database(policies=[]),
            "row policies stop": Database(policies=[("r", True, "yes", "yes")]),
            "Don't loosen a policy": Database(policies=OPEN, tasks=[("*", True, "yes", "no")]),
            "policies stop this user from": Database(policies=OPEN, tasks=[*OPEN, ("a", False, "yes", "no")]),
            "depends on a row policy with a condition": Database(policies=OPEN, tasks=[("*", True, "yes", "unsure")]),
            "without writing": Database(policies=OPEN, tasks=[*OPEN, ("*", False, "unsure", "unsure")]),
        }
        for says, broken in cases.items():
            with self.subTest(says=says), patch.multiple(bus, _status=(0.0, ""), _check=None):
                with patch.object(bus, "_pg", return_value=broken):
                    reply = self.client.get("/health")
                    self.assertEqual((reply.status_code, reply.json()["ok"]), (503, False))
                    self.assertIn(says, reply.json()["storage_problem"])
                for process in ("worker", "chat"):
                    with (patch.object(bus, "_pg", side_effect=[broken, broken, Database(policies=OPEN)]),
                          patch.object(bus.time, "sleep") as sleep):
                        bus.wait_until_ready(process)
                    self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10])
                self.assertEqual(broken.wrote, [])
        with patch.multiple(bus, _status=(0.0, "")), patch.object(bus, "_pg", return_value=Database()):
            self.assertEqual(self.client.get("/health").status_code, 200)

    def test_the_check_only_reads(self):
        healthy = Database()
        with patch.object(bus, "_pg", return_value=healthy):
            self.assertEqual(bus.storage_problem(), "")
        self.assertTrue(all(re.match(r"\s*select\b", sql) for sql in healthy.asked))
        self.assertNotRegex(" ".join(healthy.asked), r"(?i)\b(insert into|update \w+ set|delete|nextval|create|lock table)\b")

    def test_a_stalled_database_answers_in_time_shares_one_check_and_recovers(self):
        self.assertLess(bus.CHECK_SECONDS, 4)  # Fly allows five seconds for the whole page
        release = threading.Event()
        self.addCleanup(release.set)
        with patch.object(bus, "CHECK_SECONDS", 0.6), patch.object(bus, "_pg", return_value=Database(stall=release)) as connect:
            began = time.monotonic()
            with self.client as client:  # start-up finishes too
                with ThreadPoolExecutor(6) as people:
                    replies = list(people.map(lambda _: client.get("/health"), range(6)))
                self.assertLess(time.monotonic() - began, 4)
                self.assertEqual({r.status_code for r in replies}, {503})
                self.assertIn("didn't answer in time", replies[0].json()["storage_problem"])
            with ThreadPoolExecutor(3) as gates:
                self.assertEqual(len(set(gates.map(lambda _: bus.storage_problem(), range(3)))), 1)
            self.assertEqual(connect.call_count, 1, "a stuck check must not pile up more of them")
            stuck = bus._check
            release.set()
            stuck.join(5)
            self.assertFalse(stuck.is_alive())
        with patch.object(bus, "_pg", return_value=Database()) as connect:
            self.assertEqual(self.client.get("/health").status_code, 503)  # still the cached answer
            connect.assert_not_called()
            self.assertEqual(bus.storage_status(max_age=0), "")
            self.assertEqual(self.client.get("/health").status_code, 200)
            self.assertEqual(connect.call_count, 1)

    def test_a_frozen_server_ends_the_check_on_this_side(self):
        given = []

        class Frozen(Database):
            def wait(self, gen, timeout=None, **_):
                given.append(timeout)
                time.sleep(timeout)
                raise Refused("wait timeout expired")

            def execute(self, sql, *args):
                return self.wait(None, interval=0.1)

        with patch.object(bus, "CHECK_SECONDS", 0.3), patch.object(bus, "_pg", return_value=Frozen()):
            self.assertIn("didn't answer in time", bus.storage_problem())
        bus._check.join(5)
        self.assertFalse(bus._check.is_alive())
        self.assertLess(given[0], 0.31)

    def test_a_thread_page_says_503_for_an_outage_and_keeps_other_errors(self):
        class Rows:
            def __init__(self, error=None):
                self.error = error

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def cursor(self):
                return self

            def execute(self, *_):
                if self.error:
                    raise self.error

            def fetchall(self):
                return []

        with patch.object(bus, "_pg", return_value=Rows()):
            self.assertEqual(self.client.get(THREAD).json()["count"], 0)
        with patch.object(bus, "_pg", return_value=Rows(Refused(f"{SECRET}: connection refused"))):
            reply = self.client.get(THREAD)
        self.assertEqual(reply.status_code, 503)
        self.assertIn("nothing is answering", reply.json()["error"])
        self.assertNotIn(SECRET, reply.text)
        with patch.object(bus, "_pg", return_value=Rows(KeyError("a bug"))):
            self.assertEqual(self.client.get(THREAD).status_code, 500)

    def test_a_refused_connection_is_named_at_the_bus(self):
        driver = types.SimpleNamespace(OperationalError=Refused, InterfaceError=Refused, rows=types.SimpleNamespace(dict_row=None),
                                       connect=lambda *a, **k: (_ for _ in ()).throw(Refused(f"{SECRET}: connection refused")))
        with patch.object(bus, "_driver", return_value=driver):
            reply = self.client.get(THREAD)
        self.assertEqual(reply.status_code, 503)
        self.assertNotIn(SECRET, reply.text)


class CloudDatabase(Fresh):
    """In the cloud, a database problem is said clearly by web, worker and chat. None of them uses memory."""

    WRONG = {
        "missing": ({"MEMORY_BUS": "0"}, "DATABASE_URL is empty"),
        "missing on Fly with nothing else set": ({"FLY_MACHINE_ID": "m1"}, "DATABASE_URL is empty"),
        "memory mode on Fly": ({"MEMORY_BUS": "1", "FLY_MACHINE_ID": "m1"}, "set MEMORY_BUS=0"),
        "placeholder": ({"MEMORY_BUS": "0", "DATABASE_URL": f"postgresql://u:[{SECRET}]@db.example/x"}, "square brackets"),
        "unreachable": ({"MEMORY_BUS": "0", "DATABASE_URL": f"postgresql://u:{SECRET}@127.0.0.1:1/x"}, ""),
    }

    def first_words(self, module, settings):
        """Start a real process and stop it once it says it isn't started."""
        process = subprocess.Popen([sys.executable, "-m", module], cwd=ROOT, env=self.env(**settings), text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        limit = threading.Timer(60, process.kill)
        limit.start()
        out = ""
        try:
            for row in process.stdout:
                out += row
                if "NOT STARTED" in row:
                    self.assertIsNone(process.poll(), "it should wait, not exit")
                    break
        finally:
            limit.cancel()
            process.kill()
            process.wait()
            process.stdout.close()
        return out

    def test_worker_and_chat_wait_and_say_why(self):
        for module, name in (("app.dispatcher", "worker"), ("app.gateway", "chat")):
            for label, (settings, reason) in self.WRONG.items():
                with self.subTest(process=name, case=label):
                    out = self.first_words(module, settings)
                    self.assertIn(f"[{name}] NOT STARTED: ", out)
                    self.assertIn(reason, out)
                    self.assertNotIn(SECRET, out)

    def test_web_reports_unhealthy_and_says_why(self):
        for label, (settings, reason) in self.WRONG.items():
            with self.subTest(case=label):
                code, out = self.python("-c", HEALTH, **settings)
                self.assertEqual(code, 0, out)
                self.assertIn("STATUS 503 False", out)
                self.assertIn("THREAD 503 {'error': ", out)
                self.assertIn("[web] NOT READY: ", out)
                self.assertIn(reason, out)
                self.assertNotIn(SECRET, out)

    def test_a_local_computer_still_uses_memory(self):
        for settings in ({}, {"MEMORY_BUS": "1"}, {"MEMORY_BUS": "1", "DATABASE_URL": f"postgresql://u:{SECRET}@db.example/x"}):
            code, out = self.python("-c", HEALTH, **settings)
            self.assertEqual(code, 0, out)
            self.assertIn("STATUS 200 True None", out)
            self.assertIn("THREAD 200 {'thread_id': '00000000-0000-0000-0000-000000000123', 'count': 0, 'tasks': []}", out)

    def test_a_missing_driver_is_not_a_reason_to_use_memory(self):
        url = {"MEMORY_BUS": "0", "DATABASE_URL": f"postgresql://u:{SECRET}@127.0.0.1:1/x"}
        for how, why in (("missing", "isn't installed"), ("blocked", "Windows blocked one of its files")):
            code, out = self.python("-c", "from app import bus\nprint(bus._use_memory(), bus.storage_problem())\nbus.enqueue("
                                    "target_agent='anyone', task_type='x', payload={}, source='chat')", **{how: DATABASE}, **url)
            self.assertNotEqual(code, 0)
            self.assertIn("False psycopg", out)
            self.assertIn(why, out)
            self.assertIn("requirements-cloud.txt", out)
            self.assertNotIn(SECRET, out)

    def test_database_errors_become_plain_reasons_without_the_address(self):
        cases = {
            f'connection to "db.{SECRET}" failed: FATAL: password authentication failed for user "{SECRET}"': "username or password",
            f"failed to resolve host 'db.{SECRET}': getaddrinfo failed": "address wasn't found",
            f"connection to {SECRET} timeout expired": "didn't answer in time",
            f"{SECRET}: Connection refused": "nothing is answering",
            f"{SECRET} something new": "OperationalError",
        }
        required(self)
        for text, plain in cases.items():
            with self.subTest(plain=plain), patch.object(bus, "_pg", side_effect=Refused(text)):
                why = bus.storage_problem()
                self.assertIn(plain, why)
                self.assertNotIn(SECRET, why)

    def test_waiting_ends_when_the_database_answers(self):
        self.enterContext(patch.object(config, "DATABASE_REQUIRED", True))
        out = io.StringIO()
        with (patch.object(bus, "storage_problem", side_effect=["down", "down", ""]), patch.object(bus.time, "sleep") as sleep,
              redirect_stdout(out)):
            bus.wait_until_ready("worker")
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10])
        self.assertIn("[worker] database connected", out.getvalue())


if __name__ == "__main__":
    unittest.main()
