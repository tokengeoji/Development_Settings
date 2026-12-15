"""Offline provider, recovery and public CLI tests for the approved workflow."""

import json
import os
import re
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kit import agy, policy, privacy, providers, settings, workflow, workflow_io, workflow_schema
from kit.core import ROOT

GOAL = "Fix src/calc.py and add regression tests"
PLAN = dict(
    goal=GOAL, scope=dict(include=["Calculation"], exclude=["Public interface"]),
    changes=[dict(path="src/calc.py", operation="modify", summary="Handle boundary")],
    tasks=[dict(id="T1", kind="code", objective="Handle boundary", paths=["src/calc.py"],
                readonly=False, depends_on=[], criteria=["C1"])],
    risks=["Existing calculation behavior"], acceptance=[dict(id="C1", check="Boundary regression")],
    responses=[], ready=True, questions=[],
)
APPROVED = dict(strengths=["Targeted scope"], improvements=["Optional note"], corrections=[], verdict="approved")
CORRECTION = dict(id="R1", target="T1", issue="Boundary evidence is thin", required_change="Cover empty input")
REPORT = dict(
    summary="Boundary verified", changed_paths=["src/calc.py"],
    criteria=[dict(id="C1", status="passed", command_label="boundary tests",
                   counts=dict(total=2, failed=0), exit_code=0)],
)
FAKE = r"""#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path

name = Path(sys.argv[0]).name
args = sys.argv[1:]
home = Path.home()
root = home / "project"
astra, sol = "gpt-6.3-astra", "gpt-6.2-sol"
neon, carbon = "gemini-4-neon", "gemini-4-carbon"
codex = {astra: ["medium", "high", "xhigh", "max", "ultra", "persistent"], sol: ["medium", "high"]}
gemini = {neon: ["medium", "high", "xhigh"], carbon: ["medium", "high"]}
models = codex if "codex" in args else gemini

def emit(value):
    print(json.dumps(value), flush=True)

def log(value):
    with (home / "calls").open("a") as output:
        output.write(value + "\n")

def isolated():
    for key in ("DEVCTL_WORKER", "DEVCTL_SERVICE", "DEVCTL_CONTROLLER", "DEVCTL_NO_RAW"):
        assert os.environ.get(key) == "1"
    assert not any(k.startswith(("ANTIGRAVITY_", "ORCA_", "GIT_")) for k in os.environ)

if name == "orca":
    if args[:2] == ["agent","installed"]:
        result = dict(agents=[dict(id=a) for a in ("codex","antigravity")])
    elif args[:2] == ["worktree","show"]:
        result = dict(worktree=dict(id="test-worktree", hostId="local", path=str(root)))
    elif args[:2] == ["terminal","list"]:
        result = dict(terminals=[dict(handle="term_fixture")])
    elif args[:2] == ["agent","show"]:
        sid = os.environ["ORCA_AGENT_SESSION_ID"]
        assert args[2] == "orca_session_id:" + sid
        result = dict(orcaSessionId=sid, places=[dict(worktreeId="test-worktree", hostId="local", state="working")])
    elif args[:2] == ["agent","models"]:
        result = dict(models=[dict(id=m, efforts=[dict(value=e) for e in levels]) for m,levels in models.items()])
    elif args[:2] == ["orchestration","worker-start"]:
        assert "--from" in args and os.environ.get("ORCA_EXAMPLE") == "parent only"
        if os.environ.get("ORCA_STRUCTURED_SESSION") == "1":
            assert args[args.index("--from")+1] == "orca_session_id:" + os.environ["ORCA_AGENT_SESSION_ID"]
        sys.stdin.read()
        log("worker-start")
        (root / "src/calc.py").write_text("fixed = True\n")
        result = dict(dispatchId="synthetic")
    elif args[:2] == ["orchestration","worker-show"]:
        result = dict(projection=dict(outcome="succeeded"))
    else:
        sys.exit(1)
    emit(dict(ok=True,result=result))
    sys.exit()

if name == "codex" and args[0] == "app-server":
    isolated()
    for line in sys.stdin:
        msg = json.loads(line)
        method = msg["method"]
        if "id" not in msg:
            continue
        win = dict(usedPercent=100-float(os.environ.get("CODEX_LEFT","90")),resetsAt=int(time.time())+600)
        if method in ("model/list", "account/rateLimits/read"):
            log("codex-" + method)
        result = {
            "account/read":dict(account=dict(type="chatgpt",planType="pro")),
            "account/rateLimits/read":dict(rateLimits=dict(primary=win)),
            "model/list":dict(data=[dict(model=m,supportedReasoningEfforts=[dict(reasoningEffort=e) for e in levels])
                                    for m,levels in codex.items()]),
        }.get(method,{})
        emit(dict(id=msg["id"],result=result))
    sys.exit()

if name == "agy" and args[0] == "usage":
    isolated()
    log("agy-usage")
    bucket = dict(id="gemini", window="week", reset_time=int(time.time())+600,
                  remaining_fraction=float(os.environ.get("AGY_LEFT","90"))/100)
    emit(dict(command=dict(data=dict(groups=[dict(buckets=[bucket])]))))
    sys.exit()

if name == "agy" and args[-1] == "models":
    isolated()
    log("agy-models")
    emit(dict(command=dict(data=dict(models=[dict(id=m+"-"+e) for m,levels in gemini.items() for e in levels]))))
    sys.exit()

fixture = json.loads((home / "fixture").read_text())
kind = ""
if "--output-schema" in args or "--json-schema" in args:
    isolated()
    assert not list(Path.cwd().iterdir())
    assert not Path.cwd().is_relative_to(root)
    if name == "codex":
        assert args[args.index("-C")+1] == str(Path.cwd())
        assert "--skip-git-repo-check" in args and 'sandbox_mode="read-only"' in args
        assert "mcp_servers={}" in args and 'model_reasoning_effort="max"' in args
        prompt = json.loads(sys.stdin.read())
    else:
        cfg = json.loads(args[args.index("--settings")+1])
        assert cfg["toolPermission"] == "request-review" and cfg["allowNonWorkspaceAccess"] is False
        assert cfg["enableTerminalSandbox"]
        assert set(cfg["permissions"]["deny"]) == {
            "command(*)", "write_file(*)", "execute_url(*)", "read_url(*)", "mcp(*)", "read_file(*)",
        }
        assert "--sandbox" in args and "600s" in args and "xhigh" in args
        prompt = json.loads(json.loads(sys.stdin.read())["message"]["content"])
    kind = prompt["phase"]
    attempts = (home / "calls").read_text().splitlines().count(kind)
    if kind == "planner":
        value = fixture["plan"]
        if "previous_review" in prompt:
            if not os.environ.get("STALL"):
                value["risks"].append("Revised boundary case " + str(attempts))
            value["responses"] = [
                dict(id=c["id"], disposition="addressed", location="T1", explanation="Expanded cases")
                for c in prompt["previous_review"]["corrections"]
            ]
        (home / "shared").write_text(json.dumps(prompt["context"], sort_keys=True))
    else:
        value = dict(fixture["approval"])
        if kind == "plan_reviewer":
            assert json.dumps(prompt["context"], sort_keys=True) == (home / "shared").read_text()
            if attempts < int(os.environ.get("REJECT","0")):
                value.update(verdict="needs_revision", corrections=[fixture["correction"]])
        elif attempts < int(os.environ.get("FOLLOWUP","0")):
            value.update(verdict="needs_followup", corrections=[fixture["correction"]])
    log(kind)
    answer = json.dumps(value, ensure_ascii=False)
else:
    isolated()
    log("worker")
    content = sys.stdin.read()
    assert "DEVCTL_WORKFLOW_REPORT" in content
    report = fixture["report"]
    brief = next(json.loads(line) for line in content.splitlines() if line.startswith("{"))
    report["criteria"][0]["id"] = brief["task"]["criteria"][0]
    if os.environ.get("SKIP_REPORT") != "1":
        for relative in report["changed_paths"]:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("fixed = True\n" if "required_review_changes" not in brief else "fixed = bool(1)\n")
        answer = "A"*3100 + "\nDEVCTL_WORKFLOW_REPORT " + json.dumps(report)
    else:
        answer = "No evidence"

if name == "codex":
    emit(dict(type="item.completed",item=dict(type="agent_message",text=answer)))
    emit(dict(type="turn.completed",usage=dict(input_tokens=5,output_tokens=5)))
else:
    result = dict(status="SUCCESS", response=answer)
    if kind:
        result["structured_output"] = value
        emit(dict(event="init", tools=["read_file", "write_file", "run_command"]))
        emit(dict(event="delta", delta='Reviewed "read_file" and "run_command" terminology.'))
        emit(dict(event="step_update", step_type="model_response", text="Analysis complete"))
    emit(dict(event="result",result=result))
"""


class Contracts(unittest.TestCase):
    def test_approved_plan_and_graph(self):
        self.assertEqual(workflow_schema.plan(PLAN), PLAN)
        broken = json.loads(json.dumps(PLAN))
        broken["tasks"][0]["depends_on"] = ["T1"]
        with self.assertRaises(workflow_schema.Invalid):
            workflow_schema.plan(broken)
        with self.assertRaises(workflow_schema.Invalid):
            workflow_schema.review(dict(APPROVED, corrections=[CORRECTION]))
        with self.assertRaises(workflow_schema.Invalid):
            workflow_schema.review(dict(APPROVED, verdict="needs_revision"))

    def test_two_agy_result_forms(self):
        def parse(**values):
            return workflow_io.parse_events(workflow_schema.canonical(
                dict(event="result", result=dict(status="SUCCESS", **values))
            ) + b"\n", "antigravity")

        value = json.dumps(APPROVED)
        self.assertEqual(parse(response=value), APPROVED)
        self.assertEqual(parse(structured_output=APPROVED), APPROVED)
        self.assertEqual(parse(structured_output=APPROVED, response=value), APPROVED)
        for candidate in (
            dict(structured_output="{}", response=value),
            dict(structured_output=APPROVED, response="{}"),
            dict(response="```json\n" + value + "\n```"),
            dict(response='{"a":1,"a":1}'),
            dict(response='{"x":Infinity}'),
            dict(response=value, error="failure"),
            dict(response=value, finished_reason="STOP"),
        ):
            with self.subTest(candidate=candidate), self.assertRaises(workflow_schema.Invalid):
                parse(**candidate)

    def test_structured_transport_rejects_unsafe_events(self):
        for body in (
            b"\xff\n",
            b'{"type":"turn.completed"}',
            b'{"type":"item.completed","item":{"type":"command_execution"}}\n{"type":"turn.completed"}\n',
            b'{}\n' * 2049,
            b'{"type":"turn.failed"}\n',
        ):
            with self.assertRaises((workflow_schema.Invalid, UnicodeError)):
                workflow_io.parse_events(body, "codex")

    def test_wire_limit_stderr_and_timeout(self):
        cases = [
            ("import sys;sys.stdin.buffer.read();sys.stderr.buffer.write(b'a'*140000)",
             "invalid_output", 3),
            ("import sys;sys.stdin.buffer.read();sys.stdout.buffer.write(b'a'*300000)",
             "invalid_output", 3),
            ("import time;time.sleep(10)", "failed", 0.1),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for command, status, timeout in cases:
                with self.subTest(status=status, command=command), patch.object(workflow_io, "TIMEOUT", timeout):
                    with self.assertRaises(workflow_io.TurnFailure) as failure:
                        workflow_io.exchange([sys.executable, "-c", command], tmp, b"test\n")
                    self.assertEqual(failure.exception.state, status)
            with self.assertRaises(workflow_io.TurnFailure):
                workflow_io.run_structured("planner", {"agent": "codex"}, {"goal": "한" * 40000}, tmp)

    def test_context_budgets_and_no_follow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (root / "readme.txt").write_text("boundary phrase\n" * 500)
            (root / "larger.txt").write_text("fixture value\n" * 500)
            (root / "hidden.key").write_text("fixture")
            (root / "linked.txt").symlink_to(root / "readme.txt")
            subprocess.run(["git", "-C", tmp, "add", "."], check=True)
            first = workflow_io.build_context(tmp, "boundary", ["readme.txt"])
            self.assertEqual(first, workflow_io.build_context(tmp, "boundary", ["readme.txt"]))
            self.assertIn("readme.txt", first["context_manifest"]["truncated"])
            self.assertNotIn("hidden.key", first["files"])
            with self.assertRaises(workflow_schema.Withheld):
                workflow_io.build_context(tmp, "boundary", ["linked.txt"])

    def test_agy_tool_catalog_and_delta_are_not_execution(self):
        init = dict(event="init", tools=["read_file", "write_file", "run_command"])
        delta = dict(event="delta", delta='The source mentions "read_file" and "run_command".')
        result = dict(event="result", result=dict(status="SUCCESS", structured_output=APPROVED))

        def parse(*events):
            stream = b"".join(workflow_schema.canonical(event) + b"\n" for event in events)
            return workflow_io.parse_events(stream, "antigravity")

        self.assertEqual(parse(init, delta, result), APPROVED)
        for step in (
            dict(tool_info=dict(name="read_file")),
            dict(tool_call=dict(name="run_command")),
            dict(permission_request=dict(action="write_file")),
            dict(step_type="CORTEX_STEP_TYPE_RUN_COMMAND"),
            dict(step=dict(subagent_info=dict(name="assistant"))),
            dict(step=dict(type="tool-use")),
        ):
            with self.subTest(step=step), self.assertRaises(workflow_schema.Invalid):
                parse(init, delta, dict(event="step_update", **step), result)
        with self.assertRaises(workflow_schema.Invalid):
            parse(init, dict(event="delta", delta=dict(toolCall=dict(name="read_file"))), result)

    def test_source_privacy_accepts_code_and_preserves_secret_filters(self):
        for name in ("kit/settings.py", "src/auth.py", "src/auth/login.py"):
            self.assertEqual(workflow_schema.path(name), name)
        for name in (".env", ".env.local", "src/auth.json", "src/oauth_creds.json",
                     "ssl/server.pem", "ssh/id_ed25519", "deploy/service-secrets.toml"):
            with self.subTest(name=name), self.assertRaises(workflow_schema.Withheld):
                workflow_schema.path(name)
        for value in (
            "test_allow_all_settings_merge_preserve_rollback_and_doctor",
            "bc12345678" * 4,
            "abcd2345" * 8,
            "#" + "-" * 55,
            "/api/v1/users",
            "/dev/null",
            "/plan",
            "/config",
        ):
            self.assertEqual(workflow_io.text_fragment(value.encode()), value)
        for value in ("sk-" + "abcd1234" * 4, "/" + "home" + "/sample/file", "/etc/service/config",
                      "passphrase" + " = " + "SuperExampleStable"):
            with self.subTest(value=value), self.assertRaises(workflow_schema.Withheld):
                workflow_io.text_fragment(value.encode())

    def test_builtin_effort_validation_uses_model_ranges(self):
        defaults = settings.defaults()
        for field, effort in (("planner", "high"), ("planner", "xhigh"), ("plan_reviewer", "high")):
            spec = dict(defaults["workflow"][field], effort=effort)
            settings.validate_workflow({field: spec}, defaults)
        for model, effort in (("gemini-4-carbon", "xhigh"), ("gemini-4-neon", "max")):
            spec = dict(agent="antigravity", model=model, effort=effort)
            with self.assertRaises(ValueError):
                settings.validate_workflow({"plan_reviewer": spec}, defaults)

    def test_fixed_capacity_and_history(self):
        spec = dict(efforts=["max"])
        model = policy.ASTRA
        history = [dict(workflow_role="planner", agent="codex", kind="coordinator", model=model,
                        state="failed", tokens=100, seconds=2)] * 31
        self.assertEqual(policy.measurements(history, "codex", "coordinator", model), (0.5, 0.5, 0.5))
        for quota in (21, 20, 19.99, 19, 17.4, 5, 4):
            pool = dict(codex=dict(models={model: spec}, quota=providers.capacity(
                "subscription", {"codex": [[quota, providers.now() + 60]]}, True)))
            result, rows, credits = policy.plan(pool, dict(profile="balanced"), {}, "coordinator",
                                                role_override=("codex", model, "max"))
            self.assertEqual(result, "codex" if quota >= 5 else None)
            self.assertEqual(rows["codex"]["warning"], "low_quota" if 5 <= quota < 20 else None)
            self.assertIsNone(rows["codex"]["fallback"])
            self.assertFalse(credits)

    def test_fixed_role_diagnostics_and_warning_retention(self):
        spec = dict(efforts=["high"])
        model = policy.NEON
        quota = providers.capacity("subscription", {"agy-gemini": [[95, providers.now() + 60]]}, True)
        pool = dict(antigravity=dict(models={model: spec}, quota=quota))
        options = dict(role_override=("antigravity", model, "xhigh"))
        _, rows, _ = policy.plan(pool, dict(profile="balanced"), {}, "design", **options)
        self.assertEqual((rows["antigravity"]["pool"], rows["antigravity"]["reason"]),
                         ("agy-gemini", "fixed role unavailable"))
        spec["efforts"].append("xhigh")
        quota["groups"].clear()
        _, rows, _ = policy.plan(pool, dict(profile="balanced"), {}, "design", **options)
        self.assertEqual((rows["antigravity"]["pool"], rows["antigravity"]["reason"]), ("agy-gemini", "unverified"))
        data = {"stage": 4}
        for i in range(33):
            owner = {}
            job = dict(run=str(i), warning="low_quota", pool="agy-gemini", remaining=17.4,
                       soft_floor=20, hard_floor=5)
            workflow.record_admission(data, "T1", job, owner)
            workflow.record_admission(data, "T1", job, owner)
            workflow.record_admission(data, "T1", job, {})
        self.assertEqual([w["run"] for w in data["warnings"]], [str(i) for i in range(1, 33)])

    def test_legacy_defaults_only_when_requested(self):
        legacy = settings.defaults()
        privacy.inspect("defaults.json", json.dumps(legacy))
        legacy.pop("quota")
        for key in ("workflow", None):
            with self.assertRaises(ValueError):
                privacy.inspect("defaults.json", json.dumps(legacy))
            privacy.inspect("defaults.json", json.dumps(legacy), allow_legacy=True)
            if key:
                legacy.pop(key)
        legacy["workflow"] = {}
        with self.assertRaises(ValueError):
            privacy.inspect("defaults.json", json.dumps(legacy), allow_legacy=True)

    def test_closed_exit_codes(self):
        for value in workflow.state.STATES:
            with self.subTest(value=value):
                self.assertEqual(workflow.exit_code("run", {"state": value}),
                                 0 if value in workflow.SUCCESS else 2)
                self.assertEqual(workflow.exit_code("status", {"state": value}), 0)
        self.assertEqual(workflow.exit_code("run", {"state": "other"}), 1)


class WorkflowCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "project"
        (self.repo / "src").mkdir(parents=True)
        self.source = self.repo / "src/calc.py"
        self.source.write_text("fixed = False\n")
        self.state = self.home / ".local/state/devctl"
        self.env = dict(HOME=tmp.name, PATH=tmp.name + os.pathsep + os.defpath, LC_ALL="C.UTF-8",
                        ANTIGRAVITY_EXAMPLE="parent only", ORCA_EXAMPLE="parent only")
        for name in ("codex", "agy", "orca"):
            path = self.home / name
            path.write_text(FAKE)
            path.chmod(0o700)
        (self.home / "fixture").write_text(json.dumps(
            dict(plan=PLAN, approval=APPROVED, report=REPORT, correction=CORRECTION)))
        self.git("init", "-q")
        self.git("add", "src/calc.py")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture"+"@"+"example"+".invalid",
                 "commit", "-qm", "start")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def cli(self, *args, expected=0, input_="", json_output=True):
        proc = subprocess.run([str(ROOT / "devctl"), *args], cwd=self.repo, env=self.env,
                              input=input_, text=True, capture_output=True, timeout=24)
        self.assertEqual(proc.returncode, expected, (args, proc.stdout, proc.stderr))
        return json.loads(proc.stdout) if proc.stdout and json_output else proc.stdout

    def calls(self, *names):
        return [item for item in (self.home / "calls").read_text().splitlines() if item in names]

    def start(self, *args, **kwargs):
        return self.cli("workflow", "run", "--json", *args, input_=GOAL, **kwargs)

    def test_dry_run_and_isolated_argparse(self):
        result = self.start("--dry-run")
        self.assertEqual(result["mode"], "manual")
        self.assertEqual(result["availability"], "unknown")
        self.assertFalse(self.state.exists())
        self.assertFalse((self.home / "calls").exists())
        self.cli("workflow", "run", "--max-rounds", "0", expected=1)
        self.cli("workflow", "resume", "--bad", expected=1)
        self.cli("route", "--bad", expected=2)
        self.cli("workflow", "run", "--help", json_output=False)
        self.assertEqual(self.cli("workflow", "status", "--json")["workflows"], [])
        self.assertFalse(self.state.exists())

    def test_full_execution_and_marker_privacy(self):
        result = self.start("--agent", "codex")
        self.assertEqual(result["state"], "completed")
        self.assertEqual(self.calls("planner", "plan_reviewer", "worker", "deliverable_reviewer"),
                         ["planner", "plan_reviewer", "worker", "deliverable_reviewer"])
        self.assertEqual(result["checks"]["criteria"], {"C1": "passed"})
        self.assertFalse(result["checks"]["host_verified"])
        self.assertFalse((self.state / "raw").exists())
        self.assertEqual((self.state / "workflows").stat().st_mode & 0o777, 0o700)
        snap = self.state / "workflows" / (result["id"] + ".json")
        self.assertEqual(snap.stat().st_mode & 0o777, 0o600)
        for path in self.state.rglob("*.json"):
            self.assertNotIn("DEVCTL_WORKFLOW_REPORT", path.read_text())
        self.assertEqual(self.cli("workflow", "status", result["id"], "--json")["state"], "completed")
        self.assertEqual(len(self.calls("codex-model/list")), 2)

    def test_revision_and_consensus_roof(self):
        self.env["REJECT"] = "2"
        result = self.cli("workflow", "plan", "--json", input_=GOAL)
        self.assertEqual((result["state"], result["round"]), ("planned", 3))
        self.assertEqual(self.calls("planner", "plan_reviewer"), ["planner", "plan_reviewer"] * 3)
        self.assertFalse(self.calls("worker"))
        self.assertEqual(self.cli("workflow", "resume", result["id"], "--json")["state"], "planned")
        self.cli("workflow", "forget", result["id"], "--json")
        self.env["REJECT"] = "9"
        result = self.start("--max-rounds", "1", expected=2)
        self.assertEqual(result["state"], "consensus_failed")

    def test_paused_role_recovery_and_dirty_target(self):
        self.env["AGY_LEFT"] = "4"
        result = self.start("--agent", "codex", expected=2)
        self.assertEqual((result["state"], result["stage"]), ("paused", 2))
        self.env["AGY_LEFT"] = "20"
        self.source.write_text("local_change = True\n")
        result = self.cli("workflow", "resume", result["id"], "--json", expected=2)
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(self.source.read_text(), "local_change = True\n")
        self.assertEqual(self.calls("planner", "worker"), ["planner"])

    def test_low_quota_fixed_reviewers_continue_and_resume_same_id(self):
        self.env.update(CODEX_LEFT="95", AGY_LEFT="4")
        paused = self.start("--agent", "codex", expected=2)
        self.assertEqual((paused["state"], paused["stage"]), ("paused", 2))
        self.assertIn("below hard floor 5%", paused["reason"])
        self.env["AGY_LEFT"] = "5"
        result = self.cli("workflow", "resume", paused["id"], "--json")
        self.assertEqual((result["state"], result["id"]), ("completed", paused["id"]))
        self.assertEqual([w["remaining"] for w in result["warnings"]], [5, 5])
        self.assertEqual(self.calls("worker"), ["worker"])

    def test_low_quota_fixed_reviewers_complete_with_two_warnings(self):
        self.env.update(CODEX_LEFT="95", AGY_LEFT="17.4")
        result = self.start("--agent", "codex")
        self.assertEqual((result["state"], result["stage"]), ("completed", 5))
        self.assertEqual([(w["target"], w["remaining"]) for w in result["warnings"]],
                         [("plan_reviewer", 17.4), ("deliverable_reviewer", 17.4)])
        self.assertEqual(self.calls("worker"), ["worker"])
        status = self.cli("workflow", "status", result["id"], "--json")
        self.assertEqual(status["warnings"], result["warnings"])

    def test_bound_submission_and_review(self):
        result = self.start("--from", "term_fixture", "--agent", "codex")
        self.assertEqual(result["state"], "running")
        key = result["id"]
        self.cli("jobs")
        wait = self.cli("workflow", "resume", key, "--from", "term_fixture", "--json", expected=2)
        self.assertEqual(wait["state"], "awaiting_evidence")
        self.assertEqual(self.calls("worker-start"), ["worker-start"])
        report = dict(REPORT, task_id="T1", run=wait["tasks"][0]["run"])
        result = self.cli("workflow", "resume", key, "--from", "term_fixture", "--evidence", "--json",
                          input_=json.dumps([report]))
        self.assertEqual(result["state"], "completed")

    def test_structured_chat_resolves_canonical_sender(self):
        sid = "beadbead-1234-1234-1234-0123456789ab"
        sender = "orca_session_id:" + sid
        ambient = "structworker_" + sid
        self.env.update(ORCA_STRUCTURED_SESSION="1", ORCA_AGENT_SESSION_ID=sid, ORCA_TERMINAL_HANDLE=ambient)
        for args in ((), ("--from", sender), ("--from", ambient)):
            with self.subTest(args=args):
                result = self.start("--no-exec", *args)
                self.assertEqual(result["state"], "planned")
                self.cli("workflow", "forget", result["id"], "--json")
        result = self.start("--from", "orca_session_id:" + "beadbead-1234-1234-1234-000000000000", expected=1)
        self.assertIn("differs", result["error"])
        running = self.start("--agent", "codex")
        self.assertEqual(running["state"], "running")
        self.assertEqual(self.calls("worker-start"), ["worker-start"])
        self.cli("jobs")
        pending = self.cli("workflow", "resume", running["id"], "--from", sender, "--json", expected=2)
        self.assertEqual(pending["state"], "awaiting_evidence")

    def test_blocked_plan_displays_questions_in_both_formats(self):
        fixture = self.home / "fixture"
        payload = json.loads(fixture.read_text())
        question = "Which calculation branch needs adjustment?"
        payload["plan"] = dict(PLAN, changes=[], tasks=[], ready=False, questions=[question])
        fixture.write_text(json.dumps(payload))
        result = self.start(expected=2)
        self.assertEqual(result["questions"], [question])
        rendered = self.cli("workflow", "status", result["id"], json_output=False)
        self.assertIn(question, rendered)

    def test_review_diff_includes_normal_source_and_route_strings(self):
        paths = ["kit/settings.py", "src/auth.py"]
        source = (
            "# Commit " + "bc12345678" * 4 + "\n"
            "def test_allow_all_settings_merge_preserve_rollback_and_doctor():\n"
            "    return '/api/v1/users', '/dev/null'\n"
        )
        for name in paths:
            target = self.repo / name
            target.parent.mkdir(exist_ok=True)
            target.write_text(source)
        self.git("add", *paths)
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture"+"@"+"example"+".invalid",
                 "commit", "-qm", "tracked sources")
        self.set_changed_paths(paths)
        result = self.start("--agent", "codex", "--files", *paths)
        self.assertEqual(result["state"], "completed")
        self.assertEqual(self.calls("worker", "deliverable_reviewer"), ["worker", "deliverable_reviewer"])
        self.assertTrue(set(paths) <= set(json.loads((self.home / "shared").read_text())["files"]))

    def test_plan_execute_and_idempotent_replay(self):
        result = self.start("--no-exec", "--agent", "codex")
        key = result["id"]
        self.assertEqual(result["state"], "planned")
        self.assertFalse(self.calls("worker"))
        self.assertEqual(self.cli("workflow", "resume", key, "--json")["state"], "planned")
        result = self.cli("workflow", "resume", key, "--execute", "--json")
        self.assertEqual(result["state"], "completed")
        report = dict(REPORT, task_id="T1", run=result["tasks"][0]["run"])
        self.assertEqual(self.cli("workflow", "resume", key, "--evidence", "--json",
                                  input_=json.dumps([report]))["state"], "completed")
        self.assertEqual(self.calls("worker"), ["worker"])

    def test_stalled_planner(self):
        self.env.update(REJECT="1", STALL="yes")
        result = self.start("--agent", "codex", expected=2)
        self.assertEqual(result["state"], "stalled")
        self.assertEqual(self.calls("planner", "plan_reviewer", "worker"), ["planner", "plan_reviewer", "planner"])

    def test_followup_replans_and_repeats_affected_tasks(self):
        self.env["FOLLOWUP"] = "1"
        result = self.start("--agent", "codex", "--review-rounds", "2")
        self.assertEqual((result["state"], result["review_round"]), ("completed", 2))
        self.assertEqual(self.calls("planner", "plan_reviewer", "worker", "deliverable_reviewer"),
                         ["planner", "plan_reviewer", "worker", "deliverable_reviewer"] * 2)

    def test_followup_disabled_and_viewer_sees_failure(self):
        self.env["FOLLOWUP"] = "1"
        result = self.start("--agent", "codex", expected=2)
        self.assertEqual(result["state"], "needs_followup")
        self.assertEqual(self.calls("worker"), ["worker"])

    def test_four_approved_tasks_need_seven_calls(self):
        with (self.home / "fixture").open() as stream:
            data = json.load(stream)
        plan = data["plan"]
        plan["changes"] = []
        plan["tasks"] = [
            dict(id="T"+str(i), kind="test", objective="Observe check", paths=[],
                 readonly=True, depends_on=[], criteria=["C"+str(i)])
            for i in range(1, 5)
        ]
        plan["acceptance"] = [dict(id="C"+str(i), check="Verify boundary") for i in range(1, 5)]
        data["report"]["changed_paths"] = []
        (self.home / "fixture").write_text(json.dumps(data))
        result = self.start("--agent", "codex")
        self.assertEqual(result["state"], "completed")
        self.assertEqual(len(self.calls("planner", "plan_reviewer", "worker", "deliverable_reviewer")), 7)
        self.assertEqual(len(self.calls("worker")), 4)

    def test_config_scopes_and_snapshot_checksum(self):
        self.cli("config", "workflow", "mode", "complex")
        self.cli("config", "workflow", "mode", "off", "--scope", "project")
        self.assertEqual(self.start("--dry-run")["mode"], "off")
        self.cli("config", "workflow", "reset", "mode", "--scope", "project")
        local = json.loads((self.state / "settings.json").read_text())
        self.assertTrue(all("workflow" not in cfg for cfg in local["projects"].values()))
        self.assertEqual(self.start("--dry-run")["source"], "user")
        result = self.cli("workflow", "plan", "--json", input_=GOAL)
        snap = self.state / "workflows" / (result["id"] + ".json")
        snap.write_text(snap.read_text().replace('"planned"', '"completed"'))
        self.cli("workflow", "status", result["id"], "--json", expected=1)

    def set_changed_paths(self, paths):
        fixture = self.home / "fixture"
        payload = json.loads(fixture.read_text())
        plan = payload["plan"]
        plan["tasks"][0]["paths"] = paths
        plan["changes"] = [
            dict(path=name, operation="modify" if (self.repo / name).exists() else "create",
                 summary="Cover boundary") for name in paths
        ]
        payload["report"]["changed_paths"] = paths
        fixture.write_text(json.dumps(payload))

    def issue_native(self, goal):
        self.cli("config", "workflow", "mode", "complex")
        conversation = "beadbead-1111-2222-3333-123456789abc"
        cli = self.home / ".gemini/antigravity-cli"
        cli.mkdir(parents=True)
        (cli / "settings.json").write_text(json.dumps(dict(trustedWorkspaces=[str(self.repo)])))
        self.env["ANTIGRAVITY_CONVERSATION_ID"] = conversation
        event = dict(conversationId=conversation, rootConversationId=conversation, cwd=str(self.repo),
                     workspacePaths=[str(self.repo)], artifactDirectoryPath=str(cli / "brain" / conversation),
                     invocationNum=0, initialNumSteps=1, lastUserInput=goal)
        self.cli("agy", "hook", input_=json.dumps(dict(event, hookEventName="SessionStart")))
        hook = self.cli("agy", "hook", input_=json.dumps(dict(event, hookEventName="PreInvocation")))
        return re.search(r"--native-turn ([a-f0-9]+)", str(hook))[1]

    def test_native_goal_without_path_names(self):
        goal = "중복을 제거하는 기능을 구현하고 회귀 테스트도 추가해 줘"
        token = self.issue_native(goal)
        result = self.cli("workflow", "run", "--json", "--native-turn", token, "--agent", "codex", input_=goal)
        self.assertEqual(result["state"], "completed")
        self.assertIn("src/calc.py", json.loads((self.home / "shared").read_text())["files"])

    def test_native_explicit_path_limit_stays_restricted(self):
        goal = "src/calc.py 파일만 수정하고 회귀 테스트를 실행해 줘"
        token = self.issue_native(goal)
        self.set_changed_paths(["src/calc.py", "tests/test_calc.py"])
        result = self.cli("workflow", "run", "--json", "--native-turn", token, "--agent", "codex",
                          input_=goal, expected=2)
        self.assertEqual(result["state"], "invalid_output")
        self.assertFalse((self.repo / "tests/test_calc.py").exists())
        self.assertEqual(workflow.restricted_paths("Fix src/calc.py only when empty and run regression tests"), [])
        self.assertEqual(workflow.restricted_paths("Only edit src/calc.py and src/math.py. Read docs/notes.md."),
                         ["src/calc.py", "src/math.py"])

    def test_native_multiline_consumption(self):
        goal = "src/calc.py 수정하고\n회귀 테스트도 추가해 줘"
        token = self.issue_native(goal)
        self.set_changed_paths(["src/calc.py", "tests/test_calc.py"])
        self.cli("workflow", "run", "--json", "--native-turn", token, input_="wrong", expected=1)
        result = self.cli("workflow", "run", "--json", "--native-turn", token, "--agent", "codex",
                          input_=goal + ".")
        self.assertEqual(result["state"], "completed")
        cache = self.state / "agy-sessions.json"
        sessions = json.loads(cache.read_text())
        next(iter(sessions.values()))["workflow"].pop("result")
        cache.write_text(json.dumps(sessions))
        duplicate = self.cli("workflow", "run", "--json", "--native-turn", token, input_=goal)
        self.assertEqual(duplicate["id"], result["id"])
        self.assertEqual(self.calls("worker"), ["worker"])

    def test_native_lock_order_is_instance_then_ingress(self):
        text = "src/calc.py 수정하고\n회귀 테스트도 추가해 줘"
        self.assertTrue(agy.classify_workflow(text, str(self.repo)))
        self.assertIsNone(agy.classify_workflow(text + "\ncurl bad", str(self.repo)))
        with patch.object(agy, "workflow_session", side_effect=ValueError("recheck")):
            with patch.object(agy, "locked") as lock:
                with self.assertRaisesRegex(ValueError, "recheck"):
                    agy.confirm_workflow_candidate({"turn": "T1"}, str(self.repo), text, [])
                lock.assert_called_once_with("agy-turns")


@unittest.skipUnless(os.getenv("DEVCTL_TEST_WORKFLOW") == "subscription", "opt-in live workflow schema turns")
class LiveWorkflowContract(unittest.TestCase):
    def test_roles_return_schema_without_project_access(self):
        if any(os.getenv(key) for key in workflow.PRIVATE_ENV):
            self.fail("provider authentication or endpoint override present")
        with tempfile.TemporaryDirectory(prefix="devctl-live-workflow-") as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", directory], check=True)
            specs = settings.defaults()["workflow"]
            for role, contract in (("planner", workflow_schema.plan), ("plan_reviewer", workflow_schema.review)):
                spec = specs[role]
                agent = spec["agent"]
                if agent == "codex":
                    quota, models = providers.app_server()
                else:
                    quota = providers.agy_limits(json.loads(
                        providers.command(["agy", "usage", "--json"], env=providers.child_env())))
                    models = providers.local_models()
                pool = policy.pool_of(quota, agent, spec["model"])
                self.assertEqual(quota["billing"], "subscription")
                self.assertTrue(quota["login"])
                self.assertIn(spec["effort"], models[spec["model"]]["efforts"])
                self.assertTrue(quota["groups"].get(pool))
                self.assertTrue(all(left >= 20 for left, reset in quota["groups"][pool]))
                example = PLAN if role == "planner" else APPROVED
                prompt = dict(instruction="Return the supplied sample as the schema result, without tools.", sample=example)
                result = workflow_io.run_structured(role, spec, prompt, directory)
                contract(result)
                self.assertEqual(set(result), set(example))
                self.assertEqual([p.name for p in root.iterdir()], [".git"])


if __name__ == "__main__":
    unittest.main()
