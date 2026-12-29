"""Offline gateway and watchdog tests. Run: python -B scripts/test_supervisor.py"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Load the real bus mode check without reading dotenv or process credentials.
with patch.dict(sys.modules, {"dotenv": None}), patch.object(os, "environ", {}):
    from app import gateway, supervisor


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.env = self.enterContext(patch.object(os, "environ", {"FLY_PROCESS_GROUP": "chat"}))
        self.enterContext(patch.multiple(
            gateway.config,
            CHAT_PLATFORM="discord",
            DATABASE_URL="offline",
            MEMORY_BUS=False,
            DISCORD_AGENTS=("atlas", "reed", "future"),
            DISCORD_BOT_TOKENS={"atlas": "set", "reed": "", "future": "set", "unused": "set"},
        ))
        self.platform = self.enterContext(patch.object(gateway, "_platform"))
        self.platform.return_value.ready.return_value = None
        self.dispatch = self.enterContext(patch.object(gateway, "_start_inprocess_dispatcher"))
        self.supervise = self.enterContext(patch.object(supervisor, "run"))
        self.enterContext(patch.object(gateway.bus, "wait_until_ready"))  # test_setup.py covers it
        self.arm = self.enterContext(patch.object(supervisor, "arm_watchdog"))

    def test_only_configured_bots_and_no_parent_gateway_or_worker(self):
        gateway.main()
        self.supervise.assert_called_once_with(("atlas", "future"))
        self.platform.assert_not_called()
        self.dispatch.assert_not_called()
        self.arm.assert_not_called()

    def test_child_does_not_split_again_or_hide_the_roster(self):
        self.env["CHAT_AGENT"] = "future"
        gateway.main()
        self.arm.assert_called_once_with()
        self.platform.return_value.run.assert_called_once_with()
        self.supervise.assert_not_called()
        self.dispatch.assert_not_called()
        self.assertTrue(gateway.config.DISCORD_BOT_TOKENS["atlas"])

    def test_invalid_child_cannot_fall_back_to_running_every_bot(self):
        self.env["CHAT_AGENT"] = "reed"
        with self.assertRaisesRegex(SystemExit, "CHAT_AGENT"):
            gateway.main()
        self.platform.assert_not_called()
        self.supervise.assert_not_called()

    def test_no_tokens_keeps_setup_wait(self):
        gateway.config.DISCORD_BOT_TOKENS = {}
        self.platform.return_value.ready.return_value = "no tokens"
        with patch("builtins.print"), patch.object(gateway.time, "sleep", side_effect=SystemExit), self.assertRaises(SystemExit):
            gateway.main()
        self.supervise.assert_not_called()
        self.platform.return_value.run.assert_not_called()

    def test_memory_slack_and_non_chat_modes_stay_single_process(self):
        for group, platform, memory, db in (
            ("chat", "discord", True, "offline"),
            ("chat", "discord", False, ""),
            ("chat", "slack", False, "offline"),
            ("chat", "slack", True, ""),
            ("", "discord", False, "offline"),
            ("worker", "discord", False, "offline"),
            ("web", "discord", False, "offline"),
        ):
            with self.subTest(group=group, platform=platform, memory=memory, db=db):
                self.env["FLY_PROCESS_GROUP"] = group
                self.dispatch.reset_mock()
                self.platform.reset_mock()
                with patch.multiple(gateway.config, CHAT_PLATFORM=platform, MEMORY_BUS=memory, DATABASE_URL=db):
                    gateway.main()
                self.platform.return_value.run.assert_called_once_with()
                self.assertEqual(self.dispatch.call_count, int(memory or not db))
                self.supervise.assert_not_called()
                self.arm.assert_not_called()

    def test_fly_process_boundaries(self):
        fly = tomllib.loads((ROOT / "fly.toml").read_text(encoding="utf-8"))
        self.assertEqual(fly["processes"]["chat"], "./start.sh python -m app.gateway")
        self.assertEqual(fly["processes"]["worker"], "./start.sh python -m app.dispatcher")
        self.assertEqual(fly["http_service"]["processes"], ["web"])
        memory = {p: vm["memory"] for vm in fly["vm"] for p in vm["processes"]}
        self.assertEqual(memory["chat"], "1024mb")


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(os, "environ", {"FLY_PROCESS_GROUP": "chat"}))
        self.log = self.enterContext(patch("builtins.print"))

    def test_only_stalled_child_restarts_and_its_replacement_can_exit_cleanly(self):
        atlas, other = supervisor._Child("atlas"), supervisor._Child("future")
        dead, healthy, replacement = Mock(pid=1), Mock(pid=2), Mock(pid=3)
        dead.poll.return_value = -14
        healthy.poll.return_value = None
        replacement.poll.return_value = 0
        with (
            patch.object(signal, "SIGALRM", 14, create=True),
            patch.object(subprocess, "Popen", side_effect=[dead, healthy, replacement]) as spawn,
        ):
            for now in (0, 1, 1.5, 2, 3):
                atlas.tick(now)
                other.tick(now)
        self.assertEqual([c.kwargs["env"]["CHAT_AGENT"] for c in spawn.call_args_list], ["atlas", "future", "atlas"])
        for invocation in spawn.call_args_list:
            self.assertEqual(invocation.args[0], [sys.executable, "-m", "app.gateway"])
            self.assertEqual(invocation.kwargs["env"]["FLY_PROCESS_GROUP"], "chat")
        self.assertNotIn("CHAT_AGENT", os.environ)
        self.assertIn("heartbeat timeout", str(self.log.call_args_list))
        self.assertIs(other.process, healthy)
        self.assertEqual(healthy.poll.call_count, 4)
        healthy.send_signal.assert_not_called()
        self.assertEqual(atlas.restart_at, 5)

    def test_spawn_failures_back_off_until_a_stable_run(self):
        child = supervisor._Child("atlas")
        now = 1000
        with patch.object(subprocess, "Popen", side_effect=OSError):
            for delay in (1, 2, 4, 8, 16, 32, 60, 60):
                child.tick(now)
                now += delay
                self.assertEqual(child.restart_at, now)
        with patch.object(subprocess, "Popen") as spawn:
            spawn.return_value.poll.return_value = 1
            child.tick(now)
            child.tick(now + 300)
        self.assertEqual(child.restart_at, now + 301)

    def test_watchdog_only_rearms_in_supervised_children(self):
        with patch.object(supervisor, "signal") as alarms, patch.object(supervisor, "_watchdog_armed", False):
            supervisor.heartbeat()
            alarms.alarm.assert_not_called()
            supervisor.arm_watchdog()
            alarms.signal.assert_called_once_with(alarms.SIGALRM, alarms.SIG_DFL)
            supervisor.heartbeat()
            supervisor.heartbeat()
            self.assertEqual(alarms.alarm.call_args_list, [call(90), call(30), call(30)])

    @unittest.skipUnless(hasattr(signal, "SIGALRM"), "requires Fly's POSIX alarm")
    def test_kernel_expires_a_stalled_child(self):
        code = """
import signal
from app import supervisor
supervisor._STALL_SECONDS = 1
supervisor.arm_watchdog()
supervisor.heartbeat()
signal.pause()
"""
        child = subprocess.run([sys.executable, "-B", "-S", "-c", code], cwd=ROOT, env={}, timeout=5)
        self.assertEqual(child.returncode, -signal.SIGALRM)

    def test_shutdown_signals_every_child_and_reaps_a_stuck_one(self):
        handlers = {}

        def install(sig, handler):
            handlers[sig] = handler
            return signal.SIG_DFL

        for sig in (signal.SIGTERM, signal.SIGINT):
            clean, stuck = Mock(pid=1), Mock(pid=2)
            clean.poll.return_value = stuck.poll.return_value = None
            stuck.wait.side_effect = [subprocess.TimeoutExpired("gateway", 3), -9]
            with (
                self.subTest(sig=sig),
                patch.object(signal, "signal", install),
                patch.object(subprocess, "Popen", side_effect=[clean, stuck]) as spawn,
                patch.object(supervisor.time, "sleep", side_effect=lambda _, s=sig: handlers[s](s, None)),
            ):
                supervisor.run(("atlas", "future"))
            self.assertEqual(spawn.call_count, 2)
            for process in (clean, stuck):
                process.send_signal.assert_called_once_with(signal.SIGINT)
            clean.kill.assert_not_called()
            stuck.kill.assert_called_once_with()
            self.assertEqual(stuck.wait.call_count, 2)


if __name__ == "__main__":
    unittest.main()
