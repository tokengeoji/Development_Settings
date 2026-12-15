import errno
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kit import controller, policy, privacy, providers, report, settings, tools
from kit.core import ROOT, choices, now


def fixture(left, model="sample", pool="shared", billing="subscription", login=True):
    return dict(
        models={model: dict(default=True, efforts=["medium", "high"])},
        quota=providers.capacity(
            billing, {pool: [[left, now() + 3600]]} if left is not None else {}, login
        ),
    )


class UsageSamples(unittest.TestCase):
    def test_zero_missing_invalid_and_repeated_usage(self):
        def sample(*messages):
            return controller.parse_output("\n".join(map(json.dumps, messages)))

        zero = {"usage": {"input_tokens": 0, "output_tokens": 0}}
        self.assertEqual(sample(zero), ("", 0))
        for usage in ({}, {"input_tokens": True}, {"output_tokens": -1}, {"input_tokens": "0"}):
            self.assertEqual(sample({"usage": usage, "result": "ok"}), ("ok", None))
        final = {"event": "result", "result": {"usage": {"output_tokens": 5}}}
        delta = {"event": "delta", "usage": {"output_tokens": 7}}
        self.assertEqual(sample(delta, final, final), ("", 5))

    def test_finish_stats_and_dashboard_keep_measured_zero(self):
        cfg = {"profile": "balanced", "extensions": []}
        job = dict(
            state="running", kind="code", agent="codex", model="sample", effort=None,
            budget=20, start=now(), readonly=True, pool="test", bound=False,
        )
        db = dict(active={"sample": job}, pending={}, history=[])
        with patch.object(controller, "database", return_value=db), patch.object(
            controller, "write"
        ), patch.object(controller, "locked"), patch.object(controller, "snapshot"), patch.object(
            controller, "current"
        ), patch.object(controller, "config", return_value=cfg), patch.object(
            controller.memory, "complete"
        ):
            controller.finish("sample", "succeeded", tokens=0)
        self.assertEqual(report.stats(db)["measured"], 1)
        self.assertEqual(report.stats(db)["tokens"], 0)
        with patch.object(report, "read", return_value={}), patch.object(
            report, "plan", return_value=(None, {}, None)
        ), patch.object(report, "devices", return_value={}), patch.object(report, "drift", return_value=[]):
            self.assertIn("0 tokens · 1 samples", json.dumps(report.dashboard(cfg, db), ensure_ascii=False))
        db["history"][0]["tokens"] = None
        self.assertEqual(report.stats(db)["measured"], 0)
        self.assertIsNone(report.stats(db)["tokens"])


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
        for value in (0, 4, 4.99, 5, 17.4, 19, 19.99, 20, 21):
            with self.subTest(value=value):
                winner, rows, credits = policy.plan({"codex": fixture(value, policy.ASTRA)},
                                                    self.cfg, {}, "coordinator")
                self.assertEqual(winner, "codex" if value >= 5 else None)
                self.assertEqual(rows["codex"]["warning"], "low_quota" if 5 <= value < 20 else None)
                self.assertEqual(credits, {})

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
        self.assertEqual(self.pick({"a": fixture(60), "b": fixture(19)}), "a")
        db = {"active": {"x": dict(agent="a", pool="shared", reserve=2)}}
        for value, expected in ((21, "a"), (6, None)):
            result, rows, credits = policy.plan({"a": fixture(value), "b": fixture(90)},
                                                self.cfg, db, "coordinator")
            self.assertEqual(result, expected)
            self.assertEqual(rows["b"]["remaining"], value - 2)
            self.assertFalse(credits)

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
            a, rows, credit = policy.plan(
                {"a": fixture(85), "b": fixture(35, pool="b")}, self.cfg, db, "code"
            )
            samples.append(a)
            policy.commit_credits(db, "code", "balanced", rows, credit)
        self.assertTrue(50 < samples.count("a") < 80)
        self.assertEqual(db["credits"], {})
        self.assertEqual(len(db["shared_credits"]), 1)

    def test_profiles(self):
        self.assertEqual(policy.preferred("codex", "debug", "balanced"), (policy.ASTRA, "max"))
        self.assertEqual(policy.preferred("codex", "hard", "balanced"), (policy.ASTRA, "max"))
        self.assertEqual(policy.preferred("codex", "code", "fast"), (policy.LUNA, "medium"))
        self.assertEqual(policy.preferred("antigravity", "code", "original"), (policy.NEON, "high"))
        self.assertEqual(policy.preferred("antigravity", "hard", "quality"), (policy.CARBON, "max"))
        self.assertEqual(policy.preferred("antigravity", "design", "quality"), (policy.CARBON, "max"))
        self.assertEqual(policy.preferred("antigravity", "coordinator", "quality"), (policy.CARBON, "max"))
        self.assertEqual(policy.preferred("antigravity", "code", "quality"), (policy.CARBON, "high"))

    def test_low_remaining_unknown_and_eco(self):
        codex = fixture(17.4, policy.SOL, "codex")
        codex["models"][policy.LUNA] = dict(efforts=["medium"])
        agy = fixture(19, policy.CARBON, "agy-gemini")
        agents = dict(codex=codex, antigravity=agy, third=fixture(None))
        self.cfg.update(quota={"low_eco": True}, consent={"third": ["unknown"]})
        winner, rows, _ = policy.plan(agents, self.cfg, {}, "code")
        self.assertEqual(winner, "antigravity")
        self.assertEqual(rows["third"]["reason"], "verified quota preferred")
        for kwargs, model, budget, state in (
            ({}, policy.LUNA, 1800, "applied"),
            ({"explicit_profile": True}, policy.SOL, 4000, "not_applicable"),
            ({"native_turn": True}, policy.SOL, 4000, "not_applicable"),
        ):
            winner, rows, _ = policy.plan(agents, self.cfg, {}, "code", only="codex", **kwargs)
            self.assertEqual(winner, "codex")
            row = rows[winner]
            self.assertEqual((row["model"], row["budget"], row["low_eco"]), (model, budget, state))
        _, rows, _ = policy.plan(agents, self.cfg, {}, "test", only="codex")
        self.assertEqual((rows["codex"]["low_eco"], rows["codex"]["budget"]), ("unchanged", 4000))
        codex["quota"]["groups"]["codex"][0][0] = 4
        self.assertIsNone(policy.plan(agents, self.cfg, {}, "code", only="codex", low=True)[0])

    def test_quota_layer_conflicts_and_invalid_values(self):
        cfg = dict(profile="balanced", extensions=[], quota={"soft_floor": 30, "hard_floor": 10})
        self.assertEqual(settings.effective(cfg)[0]["quota"]["hard_floor"], 10)
        project = "a" * 16
        cfg["profiles"] = {"eco": {"quota": {"soft_floor": 11}}}
        cfg["projects"] = {project: {"quota": {"hard_floor": 12}}}
        with self.assertRaisesRegex(ValueError, r"profile eco, project " + project):
            settings.validate(cfg)
        for override in ({"hard_floor": 20}, {"hard_floor": -1}, {"soft_floor": 101},
                         {"soft_floor": float("nan")}, {"soft_floor": True},
                         {"low_eco": "on"}, {"other": 3}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                settings.validate(dict(profile="balanced", extensions=[], quota=override))

    def test_replay_distribution_and_core_efforts(self):
        import benchmark

        calls = []

        def capture(*args, **kwargs):
            winner, rows, credits = policy.plan(*args, **kwargs)
            if args[3] in ("coordinator", "design", "hard", "debug"):
                calls.append((winner, rows[winner]["effort"]))
            return winner, rows, credits

        with patch.object(benchmark, "plan", side_effect=capture):
            self.assertEqual(benchmark.replay(), dict(
                simulated=24, distribution={"codex": 12, "antigravity": 12}, savings=None))
        self.assertEqual(calls, ([("codex", "xhigh")] * 3 + [("antigravity", "high")]) * 2)

    def test_shared_buckets_survive_scope_changes_and_are_bounded(self):
        db = {"credits": {"code": {"codex": 0.25}}}
        codex = fixture(85, policy.SOL, "codex")
        agy = fixture(85, policy.NEON, "agy-gemini")
        agents = dict(codex=codex, antigravity=agy)
        first, rows, credits = policy.plan(agents, self.cfg, db, "code")
        policy.commit_credits(db, "code", "balanced", rows, credits)
        baseline = json.loads(json.dumps(db))
        for opts in ({"only": first}, {}):
            pool = agents if opts else {"codex": codex}
            selected, rows, credits = policy.plan(pool, self.cfg, db, "code", **opts)
            self.assertIsNotNone(selected)
            policy.commit_credits(db, "code", "balanced", rows, credits)
        self.assertEqual(db, baseline)
        agy["quota"]["groups"]["agy-gemini"][0][0] = 17.4
        codex["quota"]["groups"]["codex"][0][0] = 19
        _, rows, credits = policy.plan(agents, self.cfg, db, "code")
        policy.commit_credits(db, "code", "balanced", rows, credits)
        self.assertEqual(db, baseline)
        agy["quota"]["groups"]["agy-gemini"][0][0] = 85
        codex["quota"]["groups"]["codex"][0][0] = 85
        self.assertNotEqual(policy.plan(agents, self.cfg, db, "code")[0], first)
        for i in range(9):
            alt = dict(codex=fixture(85, policy.SOL, f"pool-{i}"), antigravity=agy)
            _, rows, credits = policy.plan(alt, self.cfg, db, "code")
            policy.commit_credits(db, "code", "balanced", rows, credits)
        self.assertEqual(len(db["shared_credits"]), 8)
        self.assertTrue(any("pool-8" in name for name in db["shared_credits"]))
        self.assertEqual(db["credits"], baseline["credits"])

    def test_eagain_retries_selected_worker_without_charging_twice(self):
        cfg = dict(profile="balanced", extensions=[], memory=False)
        agents = dict(codex=fixture(95, policy.SOL, "codex"),
                      antigravity=fixture(95, policy.NEON, "agy-gemini"))
        db = dict(active={}, pending={}, history=[], credits={})
        argv_calls = []

        def launch(argv, *args, **kwargs):
            argv_calls.append(argv)
            if len(argv_calls) == 1:
                job = next(iter(db["active"].values()))
                other, _, _ = policy.plan(agents, self.cfg, dict(db, active={}), "code")
                self.assertNotEqual(other, job["agent"])
                raise OSError(errno.EAGAIN, "retry")
            return subprocess.CompletedProcess(argv, 0, '{"result":"done"}', "")

        with patch.object(controller, "config", return_value=cfg), patch.object(
            controller, "database", return_value=db
        ), patch.object(controller, "locked"), patch.object(
            controller, "current", return_value=agents
        ), patch.object(controller, "snapshot"), patch.object(
            controller, "run", side_effect=launch
        ), patch.object(controller.time, "sleep"), patch.dict(os.environ, {"DEVCTL_NO_RAW": "1"}):
            result = controller.dispatch("code", "implement rounding for this fixture", readonly=True)
        self.assertEqual((result["state"], result["agent"], result["selection"]), ("succeeded", "codex", "weighted"))
        self.assertEqual(argv_calls[0], argv_calls[1])
        _, rows, credits = policy.plan(agents, self.cfg, {}, "code")
        self.assertEqual(db["shared_credits"][policy.credit_bucket(rows)]["balances"], credits)
        self.assertFalse(db["credits"])

    def test_agy_carbon_tiering(self):
        agy_models = {
            policy.CARBON: dict(default=False, efforts=["low", "medium", "high"]),
            policy.NEON: dict(default=False, efforts=["low", "medium", "high", "xhigh"]),
            policy.HYDROGEN: dict(default=False, efforts=["low", "medium", "high", "xhigh"]),
        }
        for kind in ("coordinator", "design", "hard", "debug", "analysis", "research", "visual"):
            model, effort = policy.choose("antigravity", agy_models, {"profile": "balanced"}, kind)
            self.assertEqual(model, policy.CARBON, kind)
            self.assertIn(effort, ("medium", "high"), kind)
        for kind in ("code", "test", "docs"):
            model, _ = policy.choose("antigravity", agy_models, {"profile": "balanced"}, kind)
            self.assertEqual(model, policy.NEON, kind)
        for kind in ("write", "rewrite", "summary", "search", "trivial", "extract"):
            model, _ = policy.choose("antigravity", agy_models, {"profile": "balanced"}, kind)
            self.assertEqual(model, policy.HYDROGEN, kind)
        # Quality profile prefers carbon for all supported high/mid tasks.
        for kind in ("coordinator", "design", "hard", "debug", "analysis", "research", "code", "test"):
            model, effort = policy.choose("antigravity", agy_models, {"profile": "quality"}, kind)
            self.assertEqual(model, policy.CARBON, kind)
            self.assertEqual(effort, "high", kind)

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
        self.assertEqual(self.pick({"antigravity": agent}), "antigravity")
        self.assertEqual(q["groups"]["agy-other"][0][0], 80)
        for fraction, percent in ((0.29, 29), (0.1999, 19.99), (0.0499, 4.99)):
            normalized = providers.agy_limits(dict(command=dict(data=dict(groups=[group("Gemini", fraction)]))))
            self.assertEqual(normalized["groups"]["agy-gemini"][0][0], percent)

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
        self.assertEqual(self.pick({"codex": agent}), "codex")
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
        self.env["USED"] = "96"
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

    def test_explicit_balanced_survives_admission_and_resume(self):
        cli = self.home / "orca"
        cli.write_text(FAKE.replace(
            'for m in ["gpt-6.3-astra","gpt-6.2-sol"]',
            'for m in ["gpt-6.3-astra","gpt-6.2-sol","gpt-6-luna"]',
        ))
        self.cli("config", "quota", "low-eco", "on")
        for index, (initial, resumed, model, budget) in enumerate((
            ((), (), policy.LUNA, 1800),
            (("--profile", "balanced"), (), policy.SOL, 4000),
            ((), ("--profile", "balanced"), policy.SOL, 4000),
        )):
            self.env["USED"] = "96"
            paused = self.cli("route", "code", "--agent", "codex", *initial,
                              stdin=f"implement rounding case {index}", expected=2)
            self.env["USED"] = "81"
            outcome = self.cli("resume", paused["key"], *resumed)
            recent = self.cli("jobs")["recent"][-1]
            self.assertEqual((outcome["model"], outcome["warning"]), (model, "low_quota"))
            self.assertEqual((recent["budget"], recent["warning"]), (budget, "low_quota"))
        result = self.cli("route", "code", "--from", "mock", "--agent", "codex", stdin="bound task")
        self.assertEqual((result["model"], result["warning"], result["effort"]),
                         (policy.LUNA, "low_quota", "medium"))
        self.assertEqual(self.cli("jobs")["recent"][-1]["warning"], "low_quota")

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
