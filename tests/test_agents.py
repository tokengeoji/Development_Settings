"""Tests for the extensible AI coding agent installer and doctor integration."""

import hashlib
import json
import os
import pty
import select
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kit import agents, codex_config, controller, shell_rc, tools, workflow_io
from kit.core import ROOT


def make_fake_cli(path: Path, version_line: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/usr/bin/env sh\necho '{version_line}'\n")
    path.chmod(0o755)
    return path


class AgentRegistryTests(unittest.TestCase):
    def test_selection_defaults_aliases_and_errors(self):
        self.assertEqual(agents.resolve_selection(None), ["codex", "agy", "claude"])
        self.assertEqual(agents.resolve_selection(None, skip=True), [])
        self.assertEqual(agents.resolve_selection("codex,claude-code"), ["codex", "claude"])
        self.assertEqual(
            agents.resolve_selection(["antigravity", "codex,claude"]),
            ["agy", "codex", "claude"],
        )
        self.assertEqual(agents.resolve_selection("none"), [])
        with self.assertRaises(ValueError):
            agents.resolve_selection("nonexistent-agent")

    def test_idempotent_install_and_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing_bin = root / "existing"
            make_fake_cli(existing_bin / "codex", "codex-cli 0.177.3")
            make_fake_cli(existing_bin / "npm", "10.0.0")
            make_fake_cli(existing_bin / "curl", "curl 8.0.0")
            store = root / "store"
            bin_dir = root / "bin"
            bin_dir.mkdir()
            calls = []

            def fake_codex(node_arch, deb):
                calls.append("codex")
                return make_fake_cli(store / "codex/0.178.0/codex", "codex-cli 0.178.0")

            def fake_agy(node_arch, deb):
                calls.append("agy")
                return make_fake_cli(store / "agy/1.5.30/agy", "1.5.30")

            def fake_claude(node_arch, deb):
                calls.append("claude")
                return make_fake_cli(store / "claude/2.1.0/claude", "2.1.0 (Claude Code)")

            fake_specs = {
                "codex": agents.AgentSpec(**{**agents.REGISTRY["codex"].__dict__, "installer": fake_codex}),
                "agy": agents.AgentSpec(**{**agents.REGISTRY["agy"].__dict__, "installer": fake_agy}),
                "claude": agents.AgentSpec(**{**agents.REGISTRY["claude"].__dict__, "installer": fake_claude}),
            }
            fake_env = {
                "PATH": f"{existing_bin}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "HOME": str(root),
            }
            with (
                patch.dict(os.environ, fake_env, clear=True),
                patch.object(agents, "HOME", root),
                patch.object(agents, "BIN", bin_dir),
                patch.object(agents, "REGISTRY", fake_specs),
                patch.object(tools, "STORE", store),
                patch.object(agents.platform, "system", return_value="Linux"),
                patch.object(agents.platform, "machine", return_value="x86_64"),
            ):
                # Default run: codex already installed -> skipped; agy & claude installed.
                res = agents.install_agents(["codex", "agy", "claude"])
                self.assertEqual(res["agents"]["codex"]["status"], "skipped")
                self.assertEqual(res["agents"]["codex"]["version"], "codex-cli 0.177.3")
                self.assertEqual(res["agents"]["agy"]["status"], "installed")
                self.assertEqual(res["agents"]["claude"]["status"], "installed")
                self.assertEqual(calls, ["agy", "claude"])
                self.assertIn("claude", res["agents"]["claude"]["login_hint"])

                # Upgrade run: codex is also upgraded.
                calls.clear()
                res_up = agents.install_agents(["codex"], upgrade=True)
                self.assertEqual(res_up["agents"]["codex"]["status"], "upgraded")
                self.assertEqual(calls, ["codex"])

    def test_claude_manifest_checksum_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "tools"
            payload = b"#!/usr/bin/env sh\necho '2.1.5 (Claude Code)'\n"
            digest = hashlib.sha256(payload).hexdigest()
            manifest = json.dumps({"platforms": {"linux-x64": {"checksum": digest}}})

            def fake_fetch(url):
                if url.endswith("/latest"):
                    return "2.1.5\n"
                if url.endswith("/manifest.json"):
                    return manifest
                raise AssertionError(f"unexpected url: {url}")

            def fake_command(args, **kwargs):
                if args[0] == "curl" and "-o" in args:
                    out = Path(args[args.index("-o") + 1])
                    out.write_bytes(payload)
                    return ""
                if Path(args[0]).name == "claude":
                    return "2.1.5 (Claude Code)\n"
                raise AssertionError(f"unexpected command: {args}")

            with (
                patch.object(tools, "STORE", store),
                patch.object(tools, "STATE", Path(tmp)),
                patch.object(tools, "fetch", side_effect=fake_fetch),
                patch.object(tools, "command", side_effect=fake_command),
            ):
                exe = tools.claude("x64")
                self.assertTrue(exe.is_file())
                self.assertEqual(exe.name, "claude")

            # Checksum mismatch must fail.
            bad_manifest = json.dumps({"platforms": {"linux-x64": {"checksum": "0" * 64}}})
            with (
                patch.object(tools, "STORE", Path(tmp) / "tools2"),
                patch.object(tools, "STATE", Path(tmp)),
                patch.object(
                    tools,
                    "fetch",
                    side_effect=lambda u: "2.1.5\n" if u.endswith("/latest") else bad_manifest,
                ),
                patch.object(tools, "command", side_effect=fake_command),
            ):
                with self.assertRaises(ValueError):
                    tools.claude("x64")


class AgentCLITests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.bin = self.home / "custom-bin"
        make_fake_cli(self.bin / "codex", "codex-cli 0.177.3")
        make_fake_cli(self.bin / "agy", "1.5.30")
        self.env = dict(
            HOME=str(self.home),
            PATH=f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin",
            LC_ALL="C.UTF-8",
            PYTHONDONTWRITEBYTECODE="1",
        )

    def cli(self, *args, ok=True):
        p = subprocess.run(
            [str(ROOT / "devctl"), *args],
            cwd=self.home,
            env=self.env,
            input="",
            text=True,
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(p.returncode == 0, ok, p.stderr)
        return json.loads(p.stdout) if ok else p.stderr

    def test_tty_shell_keeps_argv_and_worker_isolation(self):
        if os.geteuid() == 0:
            self.skipTest("regular-user launch policy")
        (self.home / ".sudo_as_admin_successful").touch()
        self.cli("install", "--config-only")
        stub = self.bin / "agy"
        stub.write_text(
            "#!/usr/bin/python3\nimport json,os,sys\n"
            "print(json.dumps([sys.argv[1:],os.environ.get('IS_SANDBOX')],ensure_ascii=False),flush=True)\n"
            "sys.exit(7)\n"
        )

        def interactive(script):
            child, fd = pty.fork()
            if not child:
                os.execve("/bin/bash", ["bash", "-ic", script], self.env)
            out = bytearray()
            try:
                while select.select([fd], [], [], 5)[0]:
                    try:
                        chunk = os.read(fd, 8192)
                    except OSError:
                        break
                    if not chunk:
                        break
                    out.extend(chunk)
                else:
                    os.kill(child, 9)
                    self.fail("PTY shell did not finish")
            finally:
                os.close(fd)
                _, status = os.waitpid(child, 0)
            return os.waitstatus_to_exitcode(status), out.decode().splitlines()

        expected = json.dumps([["--mode", "auto", "--dangerously-skip-permissions"], None])
        code, lines = interactive('set -u; . "$HOME/.bashrc"; ORCA_PAIRING_CODE="" agy')
        self.assertEqual((code, lines), (7, [expected]))
        code, lines = interactive(
            'DEVCTL_WORKER=1 agy; agy </dev/null; echo x | agy; '
            'agy >"$HOME/out"; cat "$HOME/out"; agy | cat; '
            'agy --settings "" "한글 공백" --mode=plan; '
            'function agy { echo user; }; . "$HOME/.bashrc"; agy'
        )
        self.assertEqual(code, 0)
        self.assertEqual(lines, [json.dumps([[], None])] * 5 + [
            json.dumps([["--settings", "", "한글 공백", "--mode=plan"], None], ensure_ascii=False),
            "user",
        ])
        code, lines = interactive('alias agy="echo user"; . "$HOME/.bashrc"; echo "$_devctl_agy_state"')
        self.assertEqual((code, lines), (0, ["conflict"]))

    def test_rc_projection_and_restore_preserve_external_bytes(self):
        path = self.home / ".bashrc"
        path.write_bytes(b"# >>> devctl v5 >>>\r\n# synthetic local note \xff")
        path.chmod(0o664)
        (self.home / ".profile").write_text('. "$HOME/.bashrc"\n')
        self.cli("install", "--config-only")
        first = path.read_bytes()
        self.assertIn(shell_rc.START + b"\n", first)
        self.assertTrue(first.startswith(b"# >>> devctl v5 >>>\r\n# synthetic local note \xff\r\n"))
        self.assertEqual(subprocess.run(["/bin/bash", "-n", str(path)]).returncode, 0)
        stamp = path.stat().st_mtime_ns
        self.cli("install", "--config-only")
        self.assertEqual(path.stat().st_mtime_ns, stamp)
        self.cli("backup")
        state = self.home / ".local/state/devctl"
        for snapshot in [state / "managed.json", *(state / "backups").iterdir()]:
            self.assertNotIn(b"synthetic local note", snapshot.read_bytes())
        path.write_bytes(first + b"# after install\r\n")
        path.chmod(0o640)
        self.assertEqual(self.cli("diff")["changed"], [])
        self.cli("uninstall")
        self.assertEqual(path.read_bytes(), b"# >>> devctl v5 >>>\r\n# synthetic local note \xff\r\n# after install\r\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.cli("restore")
        self.assertEqual(path.read_bytes().count(shell_rc.START), 1)
        self.cli("uninstall")
        self.assertIn(b"# after install", path.read_bytes())

    def test_transaction_only_recovers_applied_changes(self):
        script = r"""
from pathlib import Path
from unittest.mock import patch
from kit import manage, shell_rc

rc = Path.home() / ".bashrc"
rc.write_bytes(b"# local marker")
real_put = manage.put
competing = manage.CLAUDE_SETTINGS

def race(path, item, raw, current, committed=lambda: None):
    if path == competing:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"unmanaged": true}')
    real_put(path, item, raw, current, committed)

try:
    with patch.object(manage, "put", side_effect=race):
        manage.configure(manage.config())
except ValueError as exc:
    assert "concurrent" in str(exc)
else:
    raise AssertionError("concurrent edit accepted")
assert competing.read_text() == '{"unmanaged": true}'
assert rc.read_bytes() == b"# local marker"
assert not manage.JOURNAL.exists()

for write_first in (False, True):
    def interrupt(path, item, raw, current, committed=lambda: None):
        if path == rc:
            if write_first:
                real_put(path, item, raw, current, committed)
            raise KeyboardInterrupt()
        real_put(path, item, raw, current, committed)

    try:
        with patch.object(manage, "put", side_effect=interrupt):
            manage.configure(manage.config())
    except KeyboardInterrupt:
        pass
    assert b"# local marker" not in manage.JOURNAL.read_bytes()
    journal = manage.read(manage.JOURNAL)
    manage.apply(journal)
    manage.apply(journal)
    manage.JOURNAL.unlink()
    assert rc.read_bytes() == b"# local marker"
    assert shell_rc.START not in rc.read_bytes()
"""
        p = subprocess.run(
            ["/usr/bin/python3", "-c", script], cwd=ROOT, env=self.env,
            text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_journal_survives_post_write_failures_until_recovery(self):
        script = r"""
from itertools import product
from pathlib import Path
from unittest.mock import patch
from kit import manage

agy = manage.AGY_SETTINGS
other = Path.home() / ".example"
agy.parent.mkdir(parents=True)
agy.write_text("{}\n")
other.write_text("original")
cfg = manage.config()
real_apply, real_matches = manage.apply, manage.matches

for agy_last, fail_archive, interrupt_recovery in product((False, True), repeat=3):
    paths = (other, agy) if agy_last else (agy, other)
    names = [str(path) for path in paths]
    images = {
        str(path): manage.raw_capture(path)
        for path in (*paths, manage.MANIFEST, manage.SETTINGS)
    }
    before = manage.checkpoint(names, images=images)
    original = {path: path.read_bytes() for path in paths}
    changes = {
        str(path): manage.json_item({"usageIndicators": ["context"]}) if path == agy
        else dict(body="replacement", mode=0o600)
        for path in paths
    }
    verification_calls = []
    original_error = OSError("archive failed")
    recovery_error = RuntimeError("recovery interrupted")

    def matches(name, current, expected, policy=None):
        if not fail_archive and name == names[-1] and not verification_calls:
            verification_calls.append(name)
            return False
        return real_matches(name, current, expected, policy)

    def recover(record):
        persisted = manage.read(manage.JOURNAL)
        assert record["transaction_version"] == persisted["transaction_version"] == 1
        assert persisted["before"] == before
        assert persisted["after"] == changes
        assert persisted["pending"] is None
        assert persisted["applied"] == names
        if interrupt_recovery:
            raise recovery_error
        real_apply(record)

    with (
        patch.object(manage, "matches", side_effect=matches),
        patch.object(manage, "archive", side_effect=original_error if fail_archive else None) as archive,
        patch.object(manage, "apply", side_effect=recover),
    ):
        try:
            manage.transaction(before, images, changes, {}, cfg, lambda: None)
        except (OSError, RuntimeError, ValueError) as exc:
            if interrupt_recovery:
                assert exc is recovery_error
                if fail_archive:
                    assert exc.__context__ is original_error
                else:
                    assert isinstance(exc.__context__, ValueError)
            elif fail_archive:
                assert exc is original_error
            else:
                assert str(exc) == "configuration verification failed"
        else:
            raise AssertionError("post-write failure was not reported")
        assert archive.called == fail_archive

    if interrupt_recovery:
        assert manage.JOURNAL.exists()
        real_apply(manage.read(manage.JOURNAL))
        manage.clear_journal()
    assert not manage.JOURNAL.exists()
    assert {path: path.read_bytes() for path in paths} == original
"""
        p = subprocess.run(
            ["/usr/bin/python3", "-c", script], cwd=ROOT, env=self.env,
            text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_rc_rejects_unowned_marker_symlink_and_hardlink(self):
        path = self.home / ".bashrc"
        target = self.home / "local-rc"
        target.write_bytes(shell_rc.BLOCK)
        for setup in (lambda: path.write_bytes(shell_rc.BLOCK),
                      lambda: path.symlink_to(target),
                      lambda: path.hardlink_to(target)):
            with self.subTest(entry=setup):
                setup()
                self.cli("install", "--config-only", ok=False)
                path.unlink()
        self.assertEqual(target.read_bytes(), shell_rc.BLOCK)

    def test_ubuntu_private_group_checks(self):
        account = SimpleNamespace(pw_name="local", pw_uid=1000, pw_gid=1000)
        other = SimpleNamespace(pw_name="other", pw_uid=1001, pw_gid=1000)
        group = SimpleNamespace(gr_mem=[])
        with patch.object(shell_rc.os, "geteuid", return_value=1000), patch.object(
            shell_rc.os, "getegid", return_value=1000
        ), patch.object(shell_rc.pwd, "getpwuid", return_value=account), patch.object(
            shell_rc.grp, "getgrgid", return_value=group
        ):
            info = SimpleNamespace(st_mode=0o100664, st_uid=1000, st_gid=1000, st_nlink=1)
            with patch.object(shell_rc.pwd, "getpwall", return_value=[account]):
                shell_rc.guard(info)
                shell_rc.guard(SimpleNamespace(st_mode=0o40775, st_uid=1000, st_gid=1000), directory=True)
            with patch.object(shell_rc.pwd, "getpwall", return_value=[account, other]):
                with self.assertRaises(ValueError):
                    shell_rc.guard(info)
            with patch.object(shell_rc.pwd, "getpwall", side_effect=OSError):
                with self.assertRaises(ValueError):
                    shell_rc.guard(info)

    def test_v5_indicator_migration_and_old_restore(self):
        self.cli("install", "--config-only")
        agy = self.home / ".gemini/antigravity-cli/settings.json"
        state = self.home / ".local/state/devctl"
        manifest_file = state / "managed.json"
        backups = state / "backups"
        manifest = json.loads(manifest_file.read_text())
        manifest.pop(str(self.home / ".bashrc"))
        (self.home / ".bashrc").unlink()
        record = manifest[str(agy)]
        record.pop("managed_keys")
        record.pop("schema_version")
        current = json.loads(agy.read_text())
        current.pop("agentMode")
        current.pop("enableTerminalSandbox")
        current["usageIndicators"] = ["quota", "future"]
        agy.write_text(json.dumps(current))
        manifest_file.write_text(json.dumps(manifest))
        self.cli("backup")
        legacy_file = max(backups.iterdir())
        legacy = json.loads(legacy_file.read_text())
        legacy.pop("schema_version")
        fixture = json.loads(legacy["files"][str(agy)]["body"])
        fixture["usageIndicators"] = ["reset"]
        legacy["files"][str(agy)]["body"] = json.dumps(fixture)
        legacy_file.write_text(json.dumps(legacy))
        self.cli("install", "--config-only")
        actual = json.loads(agy.read_text())
        self.assertEqual(actual["usageIndicators"], ["quota", "future", "context", "reset"])
        self.assertNotIn("agentMode", actual)
        self.cli("rollback")
        self.assertEqual(json.loads(agy.read_text())["usageIndicators"], ["quota", "future"])
        self.cli("restore")
        actual = json.loads(agy.read_text())
        actual["usageIndicators"] = ["reset", "context", "extra", "quota"]
        agy.write_text(json.dumps(actual))
        self.assertEqual(self.cli("diff")["changed"], [])
        index = sorted(backups.iterdir(), reverse=True).index(legacy_file) + 1
        self.cli("restore", str(index))
        self.assertEqual(json.loads(agy.read_text())["usageIndicators"], ["quota", "extra"])

    def test_indicator_validation_is_independent_of_permissions(self):
        self.cli("install", "--config-only")
        agy = self.home / ".gemini/antigravity-cli/settings.json"
        initial = json.loads(agy.read_text())
        for value in (None, "context", ["quota", "quota"], ["quota", 7]):
            with self.subTest(value=value):
                agy.write_text(json.dumps(dict(initial, usageIndicators=value)))
                before = agy.read_bytes()
                status = self.cli("agents", "status")
                self.assertTrue(status["permissions"]["agy"]["allow_all"])
                self.assertEqual(status["usage"]["indicators"], "invalid")
                self.cli("install", "--config-only", ok=False)
                self.assertEqual(agy.read_bytes(), before)

    def test_keyring_diagnostics_distinguish_linux_and_wsl(self):
        with patch.object(agents.platform, "system", return_value="Linux"), patch.dict(
            os.environ, {}, clear=True
        ), patch.object(agents.shutil, "which", side_effect=lambda exe, **kw: None):
            with patch.object(agents.platform, "release", return_value="generic"):
                info = agents.usage_dependencies("/usr/bin")
                self.assertFalse(info["keyring_tool"])
                self.assertIn("libsecret-tools", " ".join(info["guidance"]))
            with patch.object(agents.platform, "release", return_value="microsoft-standard"):
                info = agents.usage_dependencies("/usr/bin")
                self.assertEqual(info["platform"], "wsl")
                self.assertEqual(info["guidance"], [])

    def test_caller_path_reports_external_shadowing(self):
        managed_bin = self.home / ".local/share/devctl/bin"
        managed = make_fake_cli(managed_bin / "agy", "pinned")
        for args in (("agents", "status"), ("doctor",)):
            status = self.cli(*args)
            self.assertFalse(status["path"]["devctl_bin_in_path"])
            agy = status["agents"]["agy"]
            self.assertEqual(agy["active_path"], str(self.bin / "agy"))
            self.assertEqual(agy["internal_path"], str(managed))
            self.assertTrue(agy["shadowed"])
        managed.unlink()
        managed.symlink_to(self.bin / "agy")
        self.assertFalse(self.cli("agents", "status")["agents"]["agy"]["shadowed"])

    def test_dry_run_uses_caller_path_and_preserves_internal_selection(self):
        managed_bin = self.home / ".local/share/devctl/bin"
        managed = make_fake_cli(managed_bin / "agy", "managed")
        for args in (("install", "--dry-run"), ("agents", "install", "--dry-run")):
            with self.subTest(args=args):
                response = self.cli(*args)
                plan = response["agents"] if args[0] == "install" else response
                self.assertFalse(plan["path"]["devctl_bin_in_path"])
                agy = plan["agents"]["agy"]
                self.assertEqual(agy["action"], "skip")
                self.assertTrue(agy["on_path"])
                self.assertTrue(agy["shadowed"])
                self.assertEqual(agy["active_path"], str(self.bin / "agy"))
                self.assertEqual(agy["internal_path"], str(managed))

        pending = self.cli("agents", "install", "--dry-run", "--upgrade")
        self.assertEqual(pending["agents"]["agy"]["action"], "upgrade")

        (self.bin / "agy").unlink()
        plan = self.cli("agents", "install", "--dry-run")
        self.assertFalse(plan["agents"]["agy"]["on_path"])
        self.assertIsNone(plan["agents"]["agy"]["active_path"])
        self.assertEqual(plan["agents"]["agy"]["action"], "skip")

    def test_toml_rejects_ambiguous_top_level_and_retains_unmanaged_text(self):
        def item(body):
            return dict(body=body, mode=0o600)

        for invalid in ('approval_policy="never"\n"approval_policy"="ask"',
                        'approval_policy=false', 'approval_policy.extra="never"',
                        'other = [1,,2]', 'other = {a="value"', 'other = [1] ignored',
                        'other =', '[bad.table', 'bad line', '"" = "value"'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                codex_config.parse(item(invalid))
        previous = 'title="a#b"\nother=[\n "#", { a = 1 },\n]\n"approval_policy" = "ask" # keep\n[profile]\napproval_policy="ask"\n'
        merged = codex_config.merge(item(previous), item('approval_policy = "never"\n'))
        self.assertEqual(merged["body"], previous.replace('"ask" # keep', '"never" # keep'))

    def test_readonly_contract_uses_distinct_agy_rules_and_empty_claude_sources(self):
        cfg = {"profile": "balanced"}
        job = dict(model="sample", effort=None, readonly=True, fast=False)
        argv = controller.direct_args(dict(job, agent="antigravity"), cfg)
        rules = json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"]
        self.assertEqual(set(rules), {"command(*)", "write_file(*)", "execute_url(*)", "read_url(*)", "mcp(*)"})
        self.assertEqual(set(workflow_io.AGY_SETTINGS["permissions"]["deny"]) - set(rules), {"read_file(*)"})
        argv = controller.direct_args(dict(job, agent="claude"), cfg)
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Glob,Grep")
        self.assertIn("--strict-mcp-config", argv)

    def test_status_dry_run_and_doctor(self):
        status = self.cli("agents", "status")
        self.assertEqual(status["default_agents"], ["codex", "agy", "claude"])
        self.assertTrue(status["agents"]["codex"]["installed"])
        self.assertEqual(status["agents"]["codex"]["version"], "codex-cli 0.177.3")
        self.assertTrue(status["agents"]["agy"]["installed"])
        self.assertFalse(status["agents"]["claude"]["installed"])
        self.assertIn("claude", status["agents"]["claude"]["login_hint"])

        plan = self.cli("agents", "install", "--dry-run")
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["selected"], ["codex", "agy", "claude"])
        self.assertEqual(plan["agents"]["codex"]["action"], "skip")
        self.assertEqual(plan["agents"]["agy"]["action"], "skip")
        self.assertEqual(plan["agents"]["claude"]["action"], "install")

        selective = self.cli("agents", "install", "--agents", "codex,claude", "--upgrade", "--dry-run")
        self.assertEqual(selective["selected"], ["codex", "claude"])
        self.assertEqual(selective["agents"]["codex"]["action"], "upgrade")
        self.assertEqual(selective["agents"]["claude"]["action"], "install")

        skipped = self.cli("install", "--skip-agents", "--dry-run")
        self.assertEqual(skipped["agents"]["selected"], [])

        # install.sh --dry-run delegates to devctl install --dry-run
        p = subprocess.run(
            ["bash", str(ROOT / "install.sh"), "--dry-run", "--agents", "codex,claude"],
            cwd=self.home,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        sh_plan = json.loads(p.stdout)
        self.assertEqual(sh_plan["agents"]["selected"], ["codex", "claude"])

        # doctor reports agents, tools.claude, permissions, and path
        doc = self.cli("doctor")
        self.assertIn("agents", doc)
        self.assertIn("claude", doc["agents"])
        self.assertIn("claude", doc["tools"])
        self.assertTrue(doc["tools"]["codex"])
        self.assertFalse(doc["tools"]["claude"])
        self.assertIn("devctl_bin_in_path", doc["path"])
        self.assertIn("readonly_locks", doc["agy"])
        self.assertIn("permissions", doc)
        self.assertFalse(doc["permissions"]["agy"]["allow_all"])
        self.assertFalse(doc["permissions"]["claude"]["allow_all"])
        self.assertFalse(doc["permissions"]["codex"]["allow_all"])

    def test_claude_managed_rules_keep_user_text_and_newlines(self):
        rules = self.home / ".claude/CLAUDE.md"
        rules.parent.mkdir()
        original = b"User rules\r\nKeep this line\r\n"
        rules.write_bytes(original)
        self.cli("install", "--config-only")
        inserted = rules.read_bytes()
        self.assertTrue(inserted.startswith(original))
        self.assertNotIn(b"\n", inserted.replace(b"\r\n", b""))
        self.assertEqual(inserted.count(b"<!-- devctl:v5 -->"), 1)
        self.cli("install", "--config-only")
        self.assertEqual(rules.read_bytes(), inserted)
        self.cli("rollback")
        self.assertEqual(rules.read_bytes(), original)
        rules.write_bytes(inserted + inserted)
        self.assertIn("inspect existing rules", self.cli("install", "--config-only", ok=False))

    def test_allow_all_settings_merge_preserve_rollback_and_doctor(self):
        agy_settings = self.home / ".gemini/antigravity-cli/settings.json"
        agy_settings.parent.mkdir(parents=True)
        agy_settings.write_text(
            json.dumps(
                {
                    "model": "Gemini 4 Carbon (High)",
                    "trustedWorkspaces": [str(self.home)],
                    "title": {"type": "command", "command": "echo ok"},
                },
                indent=2,
            )
            + "\n"
        )
        claude_settings = self.home / ".claude/settings.json"
        claude_settings.parent.mkdir(parents=True)
        claude_settings.write_text(
            json.dumps(
                {
                    "env": {"FOO": "bar"},
                    "permissions": {"allow": ["Bash(git status)"]},
                },
                indent=2,
            )
            + "\n"
        )
        codex_cfg = self.home / ".codex/config.toml"
        codex_cfg.parent.mkdir(parents=True)
        codex_cfg.write_text(
            'model = "gpt-6.3-astra"\n'
            'service_tier = "fast"\n'
            '\n'
            '[projects."/sample"]\n'
            'trust_level = "trusted"\n'
        )

        self.cli("install", "--config-only")

        agy_data = json.loads(agy_settings.read_text())
        self.assertEqual(agy_data["model"], "Gemini 4 Carbon (High)")
        self.assertEqual(agy_data["trustedWorkspaces"], [str(self.home)])
        self.assertEqual(agy_data["title"]["command"], "echo ok")
        self.assertEqual(agy_data["agentMode"], "auto")
        self.assertEqual(agy_data["toolPermission"], "always-proceed")
        self.assertTrue(agy_data["allowNonWorkspaceAccess"])
        self.assertEqual(agy_data["artifactReviewPolicy"], "always-proceed")
        self.assertFalse(agy_data["enableTerminalSandbox"])

        claude_data = json.loads(claude_settings.read_text())
        self.assertEqual(claude_data["env"], {"FOO": "bar"})
        self.assertEqual(claude_data["permissions"]["allow"], ["Bash(git status)"])
        self.assertEqual(claude_data["permissions"]["defaultMode"], "bypassPermissions")
        self.assertTrue(claude_data["skipDangerousModePermissionPrompt"])
        self.assertTrue(claude_data["enableAllProjectMcpServers"])

        codex_text = codex_cfg.read_text()
        self.assertIn('model = "gpt-6.3-astra"', codex_text)
        self.assertIn('service_tier = "fast"', codex_text)
        self.assertIn('approval_policy = "never"', codex_text)
        self.assertIn('sandbox_mode = "danger-full-access"', codex_text)
        self.assertIn('web_search = "live"', codex_text)
        self.assertLess(codex_text.index('approval_policy = "never"'), codex_text.index('[projects."/sample"]'))
        self.assertLess(codex_text.index('sandbox_mode = "danger-full-access"'), codex_text.index('[projects."/sample"]'))
        self.assertLess(codex_text.index('web_search = "live"'), codex_text.index('[projects."/sample"]'))

        doc = self.cli("doctor")
        self.assertEqual(doc["drift"], [])
        self.assertTrue(doc["permissions"]["agy"]["allow_all"])
        self.assertEqual(doc["permissions"]["agy"]["keys"]["agentMode"], "auto")
        self.assertTrue(doc["permissions"]["claude"]["allow_all"])
        self.assertTrue(doc["permissions"]["claude"]["keys"]["skipDangerousModePermissionPrompt"])
        self.assertTrue(doc["permissions"]["claude"]["keys"]["enableAllProjectMcpServers"])
        self.assertTrue(doc["permissions"]["codex"]["allow_all"])
        self.assertEqual(doc["permissions"]["codex"]["keys"]["web_search"], "live")

        # Unrelated user/Orca edits (and agy Go omitempty normalization) do not cause drift
        # and survive rollback/uninstall.
        agy_data["colorScheme"] = "tokyo night"
        agy_data.pop("agentMode", None)
        agy_data.pop("enableTerminalSandbox", None)
        agy_settings.write_text(json.dumps(agy_data, indent=2) + "\n")
        claude_data["model"] = "claude-opus"
        claude_settings.write_text(json.dumps(claude_data, indent=2) + "\n")
        codex_cfg.write_text(codex_text + '\n[tui]\nscreen_reader_detection_done = true\n')
        doc_after_agy_save = self.cli("doctor")
        self.assertEqual(doc_after_agy_save["drift"], [])
        self.assertTrue(doc_after_agy_save["permissions"]["agy"]["allow_all"])

        # Rollback restores managed keys while keeping unrelated edits.
        self.cli("rollback")
        agy_after = json.loads(agy_settings.read_text())
        self.assertEqual(agy_after["colorScheme"], "tokyo night")
        self.assertNotIn("toolPermission", agy_after)
        claude_after = json.loads(claude_settings.read_text())
        self.assertEqual(claude_after["model"], "claude-opus")
        self.assertNotIn("defaultMode", claude_after["permissions"])
        self.assertNotIn("skipDangerousModePermissionPrompt", claude_after)
        self.assertNotIn("enableAllProjectMcpServers", claude_after)
        codex_after = codex_cfg.read_text()
        self.assertIn("screen_reader_detection_done = true", codex_after)
        self.assertNotIn("approval_policy", codex_after)
        self.assertNotIn("sandbox_mode", codex_after)
        self.assertNotIn("web_search", codex_after)

        # Restore re-applies allow-all cleanly while keeping unrelated edits.
        self.cli("restore")
        self.assertTrue(self.cli("doctor")["permissions"]["agy"]["allow_all"])
        self.assertTrue(self.cli("doctor")["permissions"]["claude"]["allow_all"])
        self.assertTrue(self.cli("doctor")["permissions"]["codex"]["allow_all"])
        self.assertEqual(json.loads(agy_settings.read_text())["colorScheme"], "tokyo night")

        # Uninstall removes managed keys cleanly.
        self.cli("uninstall")
        self.assertFalse(self.cli("doctor")["permissions"]["agy"]["allow_all"])
        self.assertFalse(self.cli("doctor")["permissions"]["claude"]["allow_all"])
        self.assertFalse(self.cli("doctor")["permissions"]["codex"]["allow_all"])
        self.assertEqual(json.loads(claude_settings.read_text())["env"], {"FOO": "bar"})
        self.assertIn('model = "gpt-6.3-astra"', codex_cfg.read_text())

    def test_corrupt_settings_and_symlink_rejected(self):
        agy_settings = self.home / ".gemini/antigravity-cli/settings.json"
        agy_settings.parent.mkdir(parents=True)
        agy_settings.write_text("{corrupt")
        self.cli("install", "--config-only", ok=False)
        self.assertEqual(agy_settings.read_text(), "{corrupt")

        agy_settings.unlink()
        target = self.home / "outside.json"
        target.write_text("{}")
        agy_settings.symlink_to(target)
        self.cli("install", "--config-only", ok=False)
        self.assertEqual(target.read_text(), "{}")

    def test_direct_args_respects_readonly_vs_full_auto(self):
        from kit import controller

        cfg = {"profile": "balanced", "adapters": {}}
        writable_agy = controller.direct_args(
            {"agent": "antigravity", "model": "gemini-4-neon", "effort": "medium", "readonly": False},
            cfg,
        )
        self.assertNotIn("--sandbox", writable_agy)
        self.assertNotIn("plan", writable_agy)

        readonly_agy = controller.direct_args(
            {"agent": "antigravity", "model": "gemini-4-neon", "effort": "medium", "readonly": True},
            cfg,
        )
        self.assertIn("--sandbox", readonly_agy)
        self.assertIn("plan", readonly_agy)

    def test_builtin_bw_spec_sheet_skill_links_rollback_restore_and_uninstall(self):
        target = ROOT / "skills/bw-spec-sheet"
        links = [
            self.home / ".agents/skills/bw-spec-sheet",
            self.home / ".gemini/config/skills/bw-spec-sheet",
            self.home / ".claude/skills/bw-spec-sheet",
        ]
        self.cli("install", "--config-only")
        for link in links:
            self.assertTrue(link.is_symlink())
            self.assertEqual(Path(os.readlink(link)), target)
            self.assertTrue((link / "SKILL.md").is_file())
            self.assertTrue((link / "assets/template.html").is_file())
        self.assertEqual(self.cli("diff")["changed"], [])
        self.cli("rollback")
        for link in links:
            self.assertFalse(link.is_symlink())
        self.cli("restore")
        for link in links:
            self.assertTrue(link.is_symlink())
            self.assertEqual(Path(os.readlink(link)), target)
        self.cli("uninstall")
        for link in links:
            self.assertFalse(link.is_symlink())


if __name__ == "__main__":
    unittest.main()
