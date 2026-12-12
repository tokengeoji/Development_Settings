import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kit import policy, privacy, providers, tools
from kit.core import ROOT, choices, now


def fixture(left, model="sample", pool="shared", billing="subscription", login=True):
    return dict(
        models={model: dict(default=True, efforts=["medium", "high"])},
        quota=providers.capacity(
            billing, {pool: [[left, now() + 3600]]} if left is not None else {}, login
        ),
    )


class NodeArchive(unittest.TestCase):
    def test_launchers_and_unexpected_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for unsafe in (False, True):
                with tarfile.open(root / "node.tar", "w") as archive:
                    for name in ("npm", "npx"):
                        target = f"lib/node_modules/npm/bin/{name}-cli.js"
                        archive.addfile(tarfile.TarInfo("node/" + target))
                        link = tarfile.TarInfo("node/bin/" + name)
                        link.type = tarfile.SYMTYPE
                        link.linkname = "../../../outside" if unsafe else "../" + target
                        archive.addfile(link)
                    folder = tarfile.TarInfo("node/bin")
                    folder.type = tarfile.DIRTYPE
                    archive.addfile(folder)
                with tarfile.open(root / "node.tar") as archive:
                    if unsafe:
                        with self.assertRaises(ValueError):
                            tools.extract_node(archive, root / "bad")
                    else:
                        tools.extract_node(archive, root / "ok")
                        for name in ("npm", "npx"):
                            self.assertTrue((root / "ok/node/bin" / name).is_file())


class Policy(unittest.TestCase):
    def setUp(self):
        self.cfg = {"profile": "balanced"}

    def pick(self, agents, db=None, **kwargs):
        return policy.plan(agents, self.cfg, db or {}, "coordinator", **kwargs)[0]

    def test_boundary(self):
        for value, expected in [(0, None), (19, None), (20, "codex"), (21, "codex")]:
            self.assertEqual(self.pick({"codex": fixture(value, policy.ASTRA)}), expected)

    def test_alternate_and_exhausted_override(self):
        agents = {"codex": fixture(19, policy.ASTRA, "codex"), "new": fixture(65)}
        self.assertEqual(self.pick(agents), "new")
        self.assertEqual(self.pick(agents, only="codex", low=True), "codex")
        self.assertIsNone(self.pick({"new": fixture(0)}, only="new", low=True))

    def test_unknown_and_metered(self):
        info = fixture(None, billing="metered")
        self.assertIsNone(self.pick({"new": info}))
        self.cfg["consent"] = {"new": ["metered"]}
        self.assertIsNone(self.pick({"new": info}))
        self.cfg["consent"]["new"].append("unknown")
        self.assertEqual(self.pick({"new": info}), "new")
        info["quota"]["login"] = False
        self.assertIsNone(self.pick({"new": info}))

    def test_disabled(self):
        self.cfg["disabled"] = ["new"]
        self.assertIsNone(self.pick({"new": fixture(80)}))

    def test_shared(self):
        self.assertIsNone(self.pick({"a": fixture(60), "b": fixture(19)}))
        db = {"active": {"x": dict(agent="a", pool="shared", reserve=2)}}
        self.assertIsNone(self.pick({"a": fixture(21), "b": fixture(90)}, db))

    def test_refresh_required(self):
        a = fixture(60)
        a["quota"]["groups"]["shared"][0][1] = now() - 1
        self.assertIsNone(self.pick({"new": a}))
        self.assertEqual(self.pick({"new": fixture(60)}), "new")
        a = fixture(60)
        a["quota"]["at"] -= 100
        self.assertIsNone(self.pick({"new": a}))

    def test_weighted(self):
        db, samples = {"credits": {}}, []
        for _ in range(100):
            a, _, credit = policy.plan(
                {"a": fixture(85), "b": fixture(35, pool="b")}, self.cfg, db, "code"
            )
            samples.append(a)
            db["credits"]["code"] = credit
        self.assertTrue(50 < samples.count("a") < 80)

    def test_profiles(self):
        self.assertEqual(policy.preferred("codex", "debug", "balanced"), (policy.SOL, "high"))
        self.assertEqual(policy.preferred("codex", "hard", "balanced"), (policy.ASTRA, "xhigh"))
        self.assertEqual(policy.preferred("codex", "code", "fast"), (policy.LUNA, "medium"))
        self.assertEqual(policy.preferred("antigravity", "code", "original"), (policy.NEON, "high"))

    def test_new_model_not_automatically_promoted(self):
        self.cfg["defaults"] = {"new": "previous"}
        self.assertIsNone(self.pick({"new": fixture(90)}))

    def test_unsupported_extreme(self):
        a = fixture(90)
        a["models"]["sample"]["efforts"] = ["max"]
        self.assertIsNone(self.pick({"new": a}))

    def test_agy(self):
        def group(label, left):
            return dict(
                buckets=[
                    dict(id=label, window=w, remaining_fraction=r, reset_time=now() + 300)
                    for w, r in (("weekly", left), ("5h", 0.9))
                ]
            )

        q = providers.agy_limits(
            dict(command=dict(data=dict(groups=[group("Gemini", 0.19), group("Claude GPT", 0.8)])))
        )
        agent = fixture(100, policy.NEON)
        agent["quota"] = q
        self.assertIsNone(self.pick({"antigravity": agent}))
        self.assertEqual(q["groups"]["agy-other"][0][0], 80)

        for missing, valid in (("Gemini", "agy-other"), ("Claude GPT", "agy-gemini")):
            broken = group(missing, 0.1)
            del broken["buckets"][0]["reset_time"]
            groups = [broken, group("Gemini", 0.6), group("Claude GPT", 0.7)]
            q = providers.agy_limits(dict(command=dict(data=dict(groups=groups))))
            self.assertEqual(set(q["groups"]), {valid})
            agent["quota"] = q
            self.assertEqual(self.pick({"antigravity": agent}) is not None, valid == "agy-gemini")

    def test_codex(self):
        info = dict(type="chatgpt", planType="plus")
        data = dict(
            rateLimitsByLimitId=dict(
                codex=dict(
                    primary=dict(usedPercent=5, resetsAt=now() + 400),
                    secondary=dict(usedPercent=81, resetsAt=now() + 4000),
                )
            )
        )
        agent = fixture(100, policy.ASTRA)
        agent["quota"] = providers.codex_limits(info, data)
        self.assertIsNone(self.pick({"codex": agent}))
        self.assertFalse(providers.codex_limits(None, {})["login"])

    def test_choices_and_privacy(self):
        self.assertRaises(ValueError, choices, dict(profile="eco", extensions=[], extra=0))
        self.assertRaises(ValueError, choices, dict(profile="eco", extensions=["other"]))
        for text in (
            "a" + "@invalid.example",
            "gh" + "p_" + "q" * 30,
            "/" + "home" + "/sample/file",
            "password" + "=hiddenvalue",
            "ctx" + "_" + "0" * 12,
        ):
            self.assertRaises(ValueError, privacy.inspect, "README.md", text)
        self.assertRaises(ValueError, privacy.inspect, "private.json", "{}")
        self.assertRaises(
            ValueError, privacy.inspect, "choices.json", '{"profile":"eco","extensions":[],"payload":1}'
        )

    def test_secret_in_history(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(privacy, "ROOT", Path(tmp)):
            privacy.git("init", "-q", "-b", "main")
            (Path(tmp) / "README.md").write_text("sk" + "-" + "a" * 40)
            privacy.git("add", "README.md")
            self.assertRaises(ValueError, privacy.tree)
            (Path(tmp) / "README.md").write_text("safe")
            privacy.git("add", "README.md")
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Fixture",
                "GIT_COMMITTER_NAME": "Fixture",
                "GIT_AUTHOR_EMAIL": "fixture",
                "GIT_COMMITTER_EMAIL": "fixture",
            }
            with patch.dict(os.environ, env):
                privacy.git("-c", "commit.gpgsign=false", "commit", "-qm", "Sync portable choices")
            self.assertRaises(ValueError, privacy.audit)


FAKE = r"""#!/usr/bin/env python3
import json, sys, time, os
from pathlib import Path
name = Path(sys.argv[0]).name
args = sys.argv[1:]
if name == "orca":
    if args[:2] == ["agent","installed"]:
        result = {"agents":[{"id":"codex"}]}
    elif args[:2] == ["agent","models"]:
        result = {"models":[{"id":m,"efforts":[{"value":"high"},{"value":"medium"}]}
                            for m in ["gpt-6.3-astra","gpt-6.2-sol"]]}
    elif args[:2] == ["orchestration","worker-start"]:
        assert "DEVCTL_WORKER" in sys.stdin.read()
        assert "--model" in args and "--effort" in args and "--from" in args
        result = {"dispatchId":"mock"}
    elif args[:2] == ["orchestration","worker-show"]:
        result = {"projection":{"outcome":"succeeded"}}
    else:
        sys.exit(1)
    print(json.dumps(dict(ok=True,result=result)))
elif name == "codex" and args[0]=="app-server":
    expected = iter(["initialize","initialized","account/read","account/rateLimits/read","model/list"])
    for line in sys.stdin:
        msg=json.loads(line)
        method=msg["method"]
        assert method == next(expected)
        if "id" not in msg: continue
        window=dict(usedPercent=int(os.getenv("USED","30")),resetsAt=int(time.time())+600)
        result={"account/read":{"account":{"type":"chatgpt","planType":"pro"}},
                "account/rateLimits/read":{"rateLimits":{"primary":window}},
                "model/list":{"data":[]}}.get(method,{})
        print(json.dumps(dict(id=msg["id"],result=result)),flush=True)
elif name == "codex":
    assert "DEVCTL_WORKER" in sys.stdin.read()
    print(json.dumps(dict(type="item.completed",item=dict(type="agent_message",text="done"))))
    print(json.dumps(dict(type="turn.completed",usage=dict(input_tokens=45,output_tokens=5))))
else:
    sys.exit(1)
"""


class Isolated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.state = self.home / ".local/state/devctl"
        self.env = dict(
            HOME=self.tmp.name,
            PATH=self.tmp.name + os.pathsep + os.defpath,
            PYTHONDONTWRITEBYTECODE="1",
            LC_ALL="C.UTF-8",
        )
        for name in ("orca", "codex"):
            path = self.home / name
            path.write_text(FAKE)
            path.chmod(0o755)

    def cli(self, *args, stdin="", expected=0):
        res = subprocess.run(
            [str(ROOT / "devctl"), *args],
            input=stdin,
            cwd=self.home,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(res.returncode, expected, args)
        return json.loads(res.stdout) if res.stdout else None

    def test_dispatch_and_recovery(self):
        self.env["DEVCTL_NO_RAW"] = "1"
        self.env["USED"] = "81"
        result = self.cli("route", "coordinator", stdin="outline", expected=2)
        self.assertEqual(result["state"], "paused")
        self.env["USED"] = "80"
        done = self.cli("resume", result["key"])
        self.assertEqual(done["answer"], "done")
        self.assertEqual(done["tokens"], 50)
        self.assertFalse((self.state / "raw").exists())
        self.cli("route", "coordinator", stdin="outline", expected=1)
        self.assertNotIn("outline", (self.state / "dashboard.json").read_text())

    def test_orca_controller(self):
        result = self.cli("route", "code", "--from", "mock", stdin="implement")
        self.assertEqual(result["state"], "running")
        self.cli("route", "code", "--from", "mock", stdin="edit again", expected=1)
        self.assertEqual(self.cli("jobs")["recent"][0]["state"], "succeeded")

    def test_no_recursion(self):
        self.env["DEVCTL_WORKER"] = "1"
        self.cli("route", "code", stdin="nested task", expected=1)

    def test_statusline(self):
        self.cli(
            "statusline",
            stdin=json.dumps(
                dict(
                    rate_limits=dict(five_hour=dict(used_percentage=52, resets_at=now() + 10)),
                    extra="discard",
                )
            ),
        )
        self.assertNotIn("discard", (self.state / "claude.json").read_text())

    def test_install_and_restore(self):
        rules = self.home / ".codex/AGENTS.md"
        rules.parent.mkdir()
        rules.write_text("existing")
        self.cli("install", "--config-only")
        first = rules.read_bytes()
        self.cli("install", "--config-only")
        self.assertEqual(first, rules.read_bytes())
        self.assertEqual(first.count(b"<!-- devctl:v5 -->"), 1)
        self.cli("rollback")
        self.assertEqual(rules.read_text(), "existing")
        self.cli("restore")
        self.assertEqual(first, rules.read_bytes())
        self.cli("uninstall")
        self.assertEqual(rules.read_text(), "existing")

    def test_backup_drift_and_repair(self):
        self.cli("install", "--config-only")
        for _ in range(6):
            self.cli("backup")
        self.assertEqual(len(list((self.state / "backups").iterdir())), 5)
        rules = self.home / ".codex/AGENTS.md"
        rules.unlink()
        self.cli("repair")
        self.assertTrue(rules.exists())
        rules.write_text("changed")
        self.cli("uninstall", expected=1)
        self.assertEqual(rules.read_text(), "changed")

    def test_extension_replay(self):
        self.cli("profile", "eco")
        store = self.state / "tools"
        store.mkdir(exist_ok=True)
        exe = self.home / "sample-cli"
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)
        (store / "context7.json").write_text(json.dumps(["ctx7", str(exe)]))
        self.cli("extensions", "install", "context7")
        self.cli("install", "--config-only")
        self.assertEqual(self.cli("profile"), "eco")
        link = self.home / ".local/share/devctl/bin/ctx7"
        self.assertEqual(link.resolve(), exe)
        self.cli("extensions", "disable", "context7")
        self.assertFalse(link.exists())

    def test_cli_override_retained_on_resume(self):
        result = self.cli("route", "code", "--agent", "absent", stdin="override", expected=2)
        self.assertEqual(self.cli("resume", result["key"], expected=2)["state"], "paused")

    def test_manual_reconciliation(self):
        result = self.cli("route", "code", "--from", "mock", stdin="one task")
        self.cli("settle", result["key"], "failed", "--confirmed-stopped")
        self.assertEqual(self.cli("jobs")["recent"][0]["state"], "failed")

    def test_approved_models_only(self):
        self.cli("models", "approve", "codex", policy.SOL, "--effort", "max", expected=1)
        self.cli("models", "approve", "codex", policy.SOL, "--effort", "high")
        self.assertEqual(self.cli("routing", "explain", "code")["reasons"]["codex"]["effort"], "high")

    def test_previous_rules_survive_repair(self):
        path = self.home / ".codex/AGENTS.md"
        path.parent.mkdir()
        path.write_text("original")
        self.cli("install", "--config-only")
        path.unlink()
        self.cli("repair")
        self.assertIn("original", path.read_text())

    def test_interrupted_setup(self):
        self.cli("install", "--config-only")
        journal = self.state / "transaction.json"
        journal.write_bytes(next((self.state / "backups").iterdir()).read_bytes())
        self.cli("install", "--config-only", expected=1)
        self.cli("repair")
        self.assertFalse(journal.exists())
        self.assertFalse((self.home / ".codex/AGENTS.md").exists())

    def test_permissions_and_unknown_hook(self):
        self.cli("statusline", stdin="{}")
        quota = self.state / "claude.json"
        self.assertFalse(json.loads(quota.read_text())["login"])
        self.assertEqual(quota.stat().st_mode & 0o777, 0o600)

    def test_offline_simulation(self):
        data = {"codex": fixture(19, policy.ASTRA, "codex"), "antigravity": fixture(80, policy.NEON)}
        result = self.cli("routing", "simulate", "coordinator", stdin=json.dumps(data))
        self.assertEqual(result["selected"], "antigravity")

    def test_three_readers(self):
        for n in range(3):
            self.cli("route", "code", "--from", "mock", "--read-only", stdin=f"review {n}")
        self.cli("route", "code", "--from", "mock", "--read-only", stdin="one too many", expected=1)
        self.assertFalse(self.cli("jobs")["active"])
