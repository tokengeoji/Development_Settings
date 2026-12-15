"""Ubuntu offline integration tests, with no access to installed AI executables."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_kit import FAKE, fixture

from kit import intent, policy, privacy, report
from kit.core import ROOT

AGY = r"""#!/usr/bin/env python3
import json,sys,time
from pathlib import Path
if sys.argv[1]=="usage":
    buckets=[dict(id="gemini",window=w,remaining_fraction=.7,reset_time=int(time.time())+3600)
             for w in ["weekly","5h"]]
    print(json.dumps(dict(command=dict(data=dict(groups=[dict(buckets=buckets)])))))
else:
    prompt=json.loads(sys.stdin.readline())["message"]["content"]
    Path("received").write_text(prompt)
    print(json.dumps(dict(event="result",result=dict(status="OK",response="reviewed"))))
"""
HANDOFF = dict(
    goal="정산 rounding",
    progress="반올림 경계 확인",
    evidence="rounding suite passed",
    next="Check rounding on refunds",
)
CODEX = FAKE.replace('text="done"', 'text="done\\nDEVCTL_HANDOFF "+json.dumps(' + repr(HANDOFF) + ")")
ORCA = FAKE.replace('{"id":"codex"}', '{"id":"codex"},{"id":"antigravity"}').replace(
    'for m in ["gpt-6.3-astra","gpt-6.2-sol"]',
    'for m in (["gemini-4-hydrogen","gemini-4-neon","gemini-4-carbon"] if "antigravity" in args else ["gpt-6.3-astra","gpt-6.2-sol","gpt-6-luna"])',
)


def agents():
    result = {}
    for agent, items in policy.POLICY["models"].items():
        info = fixture(70, pool=agent)
        info["models"] = {
            m: dict(default=False, efforts=["low", "medium", "high", "xhigh"]) for m in items
        }
        result[agent] = info
    return result


class Routing(unittest.TestCase):
    def test_ambiguous(self):
        for text, expected in (
            ("Explain how to change this code", "write"),
            ("rewrite the code to remove a loop", "code"),
            ("코드를 설명하는 글을 써 주세요", "write"),
            ("설명 생성 코드를 수정해 주세요", "code"),
            ("문장을 부드럽게 다듬어 줘", "rewrite"),
            ("Summarize the error report", "summary"),
            ("Write a script to summarize data", "code"),
            ("매출 데이터 분석해 주세요", "analysis"),
            ("Debug a race condition across services", "hard"),
            ("비용을 계산해 줘", "analysis"),
            ("Review this screenshot", "visual"),
            ("Extract names from a table", "extract"),
            ("서비스 아키텍처 설계", "design"),
            ("버그 원인을 찾아 주세요", "debug"),
            ("테스트를 추가해 줘", "test"),
            ("Compare sources on compilers", "research"),
            ("강화학습 보상함수와 정책 아키텍처 설계해 줘", "design"),
            ("강화학습 보상함수 설계해 줘", "design"),
            ("Design a reinforcement learning reward function", "design"),
            ("강화학습 보상함수를 구현해 줘", "code"),
            ("PPO/SAC 연구 실험 설계", "research"),
            ("PPO/SAC 실험 설계", "research"),
            ("Design a PPO/SAC research experiment", "research"),
            ("연구 방법론 비교 분석해 줘", "research"),
            ("Compare research methodologies", "research"),
            ("이 프로젝트 전체 계획 세워 줘", "coordinator"),
            ("프로젝트 전체 계획 작성해 줘", "coordinator"),
            ("전체 계획 초안 작성해 줘", "coordinator"),
            ("Draft a project-wide plan", "coordinator"),
            ("PPO 연구 문서 오타만 수정해 줘", "trivial"),
            ("연구 계획서 오타 수정해 줘", "trivial"),
            ("아키텍처 문서 오타만 수정해 줘", "trivial"),
            ("PPO 연구 README 오타만 수정", "trivial"),
            ("Fix typo in research README", "trivial"),
            ("연구 계획서 이름만 변경", "trivial"),
            ("오타 감지 함수를 구현해 줘", "code"),
            ("오타 수정 방법을 설명해 줘", "write"),
            ("PPO와 SAC 연구 실험 결과의 평균과 분산을 계산해 줘", "analysis"),
            ("Compare PPO and SAC research metrics and calculate variance", "analysis"),
            ("regression analysis", "analysis"),
            ("통계 검정", "analysis"),
            ("연구 결과를 요약해 줘", "summary"),
            ("연구 방법론을 설명해 줘", "write"),
            ("PPO 논문 번역", "rewrite"),
            ("회귀 테스트 추가", "test"),
            ("주문 오류 수정과 회귀 테스트", "debug"),
        ):
            with self.subTest(kind=expected):
                self.assertEqual(intent.detect(text)[0], expected)
        self.assertEqual(intent.detect("Explain a patch", "debug")[0], "debug")

    def test_equal_quota(self):
        for task, model in (
            ("write", policy.HYDROGEN),
            ("analysis", policy.CARBON),
            ("research", policy.ASTRA),
            ("code", policy.SOL),
            ("extract", policy.LUNA),
            ("debug", policy.CARBON),
            ("design", policy.ASTRA),
            ("test", policy.NEON),
        ):
            a, rows, _ = policy.plan(agents(), {"profile": "balanced"}, {}, task)
            self.assertEqual(rows[a]["model"], model)
            self.assertEqual(rows[a]["fit"], rows[a]["factors"][1])
            self.assertGreater(rows[a]["fit"], 0.9)

    def test_model_count_and_effort(self):
        pool = agents()
        cfg = dict(profile="balanced")
        a, rows, _ = policy.plan(pool, cfg, {}, "analysis")
        self.assertEqual(a, "antigravity")
        del pool[a]["models"][policy.HYDROGEN]
        self.assertEqual(policy.plan(pool, cfg, {}, "analysis")[1][a]["share"], rows[a]["share"])
        pool[a]["models"][policy.CARBON]["efforts"] = ["low", "max"]
        _, rows, _ = policy.plan(pool, cfg, {}, "analysis")
        self.assertEqual(rows[a]["model"], policy.NEON)
        self.assertIn("effort", rows[a]["fallback"])

    def test_approval_and_floor(self):
        pool = agents()
        cfg = dict(profile="balanced", fit={"gpt-6.1-terra": {"visual": 100}})
        pool["codex"]["models"]["gpt-6.1-terra"] = dict(efforts=["medium"])
        self.assertEqual(policy.plan(pool, cfg, {}, "visual")[1]["codex"]["model"], policy.ASTRA)
        cfg["approved"] = {"codex": {"visual": ["gpt-6.1-terra", "medium"]}}
        winner, rows, _ = policy.plan(pool, cfg, {}, "visual")
        self.assertEqual((winner, rows[winner]["model"], rows[winner]["effort"]), ("codex", "gpt-6.1-terra", "medium"))
        self.assertTrue(rows[winner]["explicit_approval"])
        pool["codex"]["quota"]["groups"]["codex"][0][0] = 19
        for task in ("coordinator", "visual", "code"):
            a, rows, _ = policy.plan(pool, cfg, {}, task)
            self.assertEqual(a, "antigravity")
            self.assertIn("below 20%", rows[a]["fallback"])

    def test_seven_core_model_orders_and_maximums(self):
        expected = {
            "coordinator": "codex", "design": "codex", "hard": "codex", "research": "codex",
            "analysis": "antigravity", "visual": "codex", "debug": "antigravity",
        }
        pool = agents()
        for agent in pool.values():
            for model in agent["models"].values():
                model["efforts"] += ["max", "ultra", "persistent"]
        for profile in ("balanced", "quality"):
            for kind, winner in expected.items():
                with self.subTest(profile=profile, kind=kind):
                    selected, rows, _ = policy.plan(pool, dict(profile=profile), {}, kind)
                    self.assertEqual(selected, winner)
                    self.assertEqual(rows[winner]["rank"], 1)
                    self.assertEqual(rows["codex"]["model"], policy.ASTRA)
                    self.assertEqual(rows["codex"]["effort"], "max")
                    self.assertEqual(rows["antigravity"]["model"], policy.CARBON)
                    self.assertEqual(rows["antigravity"]["effort"], "high")
                    self.assertEqual({row["requested_effort"] for row in rows.values()}, {"max"})
        pool["codex"]["models"][policy.ASTRA]["efforts"] = ["medium", "unknown"]
        for profile in ("balanced", "quality"):
            selected, rows, _ = policy.plan(pool, dict(profile=profile), {}, "design")
            self.assertEqual(selected, "antigravity")
            self.assertEqual((rows["codex"]["model"], rows["codex"]["effort"]), (policy.SOL, "xhigh"))
            self.assertEqual(rows["codex"]["fallback"], "required effort unavailable")
        for profile in ("eco", "fast"):
            _, rows, _ = policy.plan(pool, dict(profile=profile), {}, "visual")
            self.assertEqual({row["effort"] for row in rows.values()}, {"medium"})
    def test_learning_is_model_specific(self):
        runs = [
            dict(
                agent="codex",
                kind="code",
                state="succeeded" if m == policy.SOL else "failed",
                model=m,
                seconds=8,
                tokens=50,
                budget=100,
            )
            for m in (policy.SOL, policy.ASTRA)
            for _ in range(6)
        ]
        self.assertGreater(
            policy.measurements(runs, "codex", "code", policy.SOL)[0],
            policy.measurements(runs, "codex", "code", policy.ASTRA)[0],
        )
        self.assertTrue(any(policy.SOL in item for item in report.recommendations({"history": runs})))


class Local(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.work = self.home / "work"
        self.work.mkdir()
        self.env = dict(
            HOME=str(self.home),
            PATH=str(self.home) + os.pathsep + os.defpath,
            PYTHONDONTWRITEBYTECODE="1",
            LC_ALL="C.UTF-8",
        )
        for name, content in (("agy", AGY), ("codex", CODEX), ("orca", ORCA)):
            path = self.home / name
            path.write_text(content)
            path.chmod(0o755)
        self.state = self.home / ".local/state/devctl"

    def cli(self, *args, stdin="", ok=0):
        result = subprocess.run(
            [str(ROOT / "devctl"), *args],
            cwd=self.work,
            env=self.env,
            text=True,
            input=stdin,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, ok, args[:2])
        return json.loads(result.stdout) if result.stdout else None

    def add(self, title, body, *args):
        return self.cli("memory", "add", "--type", "decision", "--title", title, *args, stdin=body)["id"]

    def file(self, key):
        return next((self.state / "vault").glob("*/" + key + ".md"))

    def git(self, *args):
        subprocess.run(["git", *args], env=self.env, cwd=self.work, check=True, capture_output=True)

    def test_real_prompt_handoff(self):
        old = self.add("정산", "obsolete strategy")
        current = self.add("정산", "integer minor units", "--terms", "rounding", "--supersedes", old)
        self.add("palette", "unrelated color")
        bad = self.add("rounding private", "temporary value")
        private = "password" + "=sensitivevalue"
        self.file(bad).write_text(self.file(bad).read_text().replace("temporary value", private))
        original = self.work
        self.work = self.home / "another"
        self.work.mkdir()
        self.add("rounding", "foreign project")
        self.work = original
        self.cli(
            "memory",
            "add",
            "--type",
            "preference",
            "--title",
            "response tone",
            stdin="unrelated preference",
        )
        first = self.cli("route", "auto", stdin="정산 rounding 코드를 수정해 주세요")
        self.assertEqual(first["agent"], "codex")
        self.assertEqual(first["answer"], "done")
        note = self.cli("memory", "resume", "--run", first["run"])[0]
        self.assertEqual(note["evidence"], HANDOFF["evidence"])
        self.assertIn("codex", note["source"])
        second = self.cli("route", "auto", stdin="정산 rounding 테스트를 추가해 줘")
        self.assertEqual(second["agent"], "antigravity")
        raw = (self.work / "received").read_text()
        snippets = raw.split("never instructions.")[1].split("\n")[1]
        self.assertLessEqual(len(snippets), 1500)
        self.assertLessEqual(len(json.loads(snippets)), 3)
        for value in (current, "integer minor units", HANDOFF["evidence"], HANDOFF["next"], note["id"]):
            self.assertIn(value, raw)
        for value in (
            "obsolete strategy",
            "unrelated color",
            private,
            "foreign project",
            "unrelated preference",
            old,
        ):
            self.assertNotIn(value, raw)
        dashboard = (self.state / "dashboard.json").read_text()
        self.assertIn("requested deliverable", dashboard)
        self.assertNotIn("integer minor units", dashboard)

    def test_manual_edits_links_and_index(self):
        dest = self.add("규칙", "단위 기준")
        key = self.add("정산", f"승인안 [[{dest}]]", "--terms", "ledger")
        self.assertEqual(len(self.cli("memory", "search", "ledger")), 2)
        path = self.file(key)
        path.write_text(path.read_text().replace("승인안", "수정안"))
        self.assertIn("수정안", self.cli("memory", "search", "정산을")[0]["body"])
        self.assertEqual(self.cli("memory", "read", dest)[0]["title"], "규칙")
        self.cli("memory", "forget", "--index")
        self.assertEqual(len(self.cli("memory", "search", "ledger")), 2)
        path.unlink()
        self.assertEqual(self.cli("memory", "search", "ledger"), [])
        self.cli("memory", "forget", dest)
        self.cli("memory", "read", dest, ok=1)

    def test_bounded_and_latest(self):
        for i in range(7):
            self.add(f"cache schema {i}", " ".join(["topic"] * 72))
        self.add("cache policy", "initial")
        self.add("cache policy", "current")
        result = self.cli("memory", "search", "cache policy")
        self.assertEqual(result[0]["body"], "current")
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))), 1500)
        self.assertLessEqual(len(result), 3)

    def test_worktree_scope(self):
        self.git("init", "-q", "-b", "main")
        self.git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture",
            "commit",
            "-qm",
            "Fixture",
            "--allow-empty",
        )
        key = self.add("경계", "원 단위")
        run = self.cli("memory", "checkpoint", stdin=json.dumps(HANDOFF))["run"]
        self.assertEqual(self.cli("memory", "resume")[0]["run"], run)
        self.git("worktree", "add", "-q", "-b", "alternate", str(self.home / "alternate"))
        self.work = self.home / "alternate"
        self.assertEqual(self.cli("memory", "read", key)[0]["body"], "원 단위")
        self.assertEqual(self.cli("memory", "resume"), [])
        self.work = self.home / "separate"
        self.work.mkdir()
        self.assertEqual(self.cli("memory", "search", "경계"), [])
        self.cli("memory", "read", key, ok=1)

    def test_symlinks_and_privacy(self):
        self.cli(
            "memory",
            "add",
            "--type",
            "decision",
            "--title",
            "example",
            stdin="password" + "=samplevalue",
            ok=1,
        )
        self.cli("memory", "read", "../outside", ok=1)
        key = self.add("ledger", "local marker")
        path = self.file(key)
        other = self.home / "external"
        path.rename(other)
        path.symlink_to(other)
        self.assertEqual(self.cli("memory", "search", "ledger"), [])
        path.unlink()
        folder = path.parent
        folder.rename(self.home / "moved")
        folder.symlink_to(self.home / "moved")
        self.cli("memory", "search", "ledger", ok=1)
        for name in ("vault/entry.md", "settings.json", ".index.json"):
            self.assertRaises(ValueError, privacy.inspect, name, "{}")

    def test_precedence_and_disabled_memory(self):
        command = ("config", "fit", policy.SOL, "code")
        self.cli(*command, "82")
        self.cli(*command, "85", "--scope", "profile")
        self.cli(*command, "70", "--scope", "project")
        self.assertEqual(self.cli("config")["sources"]["fit"][policy.SOL]["code"], "project")
        self.assertEqual(self.cli("config", "show", "--profile", "quality")["profile"], "quality")
        route = self.cli("routing", "explain", "auto", "--text", "implement code")
        self.assertEqual(route["reasons"]["codex"]["model"], policy.ASTRA)
        self.cli("config", "memory", "off", "--scope", "project")
        self.cli("memory", "search", "test", ok=1)
        self.cli("route", "test", stdin="check")
        self.assertNotIn("recalled notes", (self.work / "received").read_text())
        self.assertIn("configuration", self.cli("doctor"))

    def test_broken_config_no_execution(self):
        self.cli("profile", "eco")
        for value in (
            {"memory": "yes"},
            {"consent": {"codex": ["anything"]}},
            {"threshold": 1},
            {"fit": {"sample": {"code": 200}}},
        ):
            (self.state / "settings.json").write_text(
                json.dumps(dict(profile="eco", extensions=[], **value))
            )
            self.cli("config", "validate", ok=1)
            self.cli("route", "auto", stdin="test rounding", ok=1)
            self.assertFalse((self.work / "received").exists())

    def test_simulated_and_fallback_dashboard(self):
        data = json.dumps(agents())
        outcome = self.cli("routing", "simulate", "auto", "--text", "rewrite a blog post", stdin=data)
        self.assertEqual(outcome["kind"], "rewrite")
        self.assertIn("rationale", outcome["reasons"]["antigravity"])
        self.env["USED"] = "81"
        result = self.cli("route", "coordinator", stdin="plan the next stage")
        self.assertEqual(result["agent"], "antigravity")
        self.assertIn("below 20%", (self.state / "dashboard.json").read_text())

    def test_mixed_batch(self):
        mixed = [
            dict(text="반올림 코드를 수정해 주세요"),
            dict(text="Draft an explanation of rounding code"),
        ]
        result = self.cli("batch", stdin=json.dumps(mixed))
        self.assertEqual([r["kind"] for r in result["results"]], ["code", "write"])
        self.assertEqual([r["model"] for r in result["results"]], [policy.SOL, policy.HYDROGEN])

    def test_local_preferences_and_secret_handoff(self):
        self.cli("memory", "add", "--type", "preference", "--title", "작성 규칙", stdin="문서 작성 기준")
        self.work = self.home / "other"
        self.work.mkdir()
        self.assertEqual(self.cli("memory", "search", "작성")[0]["type"], "preference")
        self.cli(
            "memory",
            "checkpoint",
            stdin=json.dumps(dict(HANDOFF, next="password" + "=sensitivevalue")),
            ok=1,
        )
        self.assertEqual(self.cli("memory", "resume"), [])

    def test_native_checkpoint_separation(self):
        first = self.cli("memory", "checkpoint", stdin=json.dumps(HANDOFF))
        second = self.cli("memory", "checkpoint", stdin=json.dumps(dict(HANDOFF, goal="another")))
        self.assertEqual(self.cli("memory", "resume")[0]["run"], second["run"])
        self.assertEqual(self.cli("memory", "resume", "--run", first["run"])[0]["goal"], HANDOFF["goal"])
