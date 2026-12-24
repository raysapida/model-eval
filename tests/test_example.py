"""Build the example task and replay its three commits end to end (git and /usr/bin/python3; on macOS
the scoring runs in the sandbox). No model is called."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASK = "example/format-duration"


class ExampleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = os.path.realpath(cls.tmp.name)
        cls.env = {**os.environ, "EVALS_HOME": f"{base}/evals", "EVALS_WORK": f"{base}/work"}
        cls.env.pop("EVALS_ISOLATION", None)
        cls.env.pop("EVALS_ALLOW_UNSANDBOXED", None)
        cls.py("example/setup.py")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def py(cls, *args, ok=True):
        r = subprocess.run([sys.executable, *args], cwd=ROOT, env=cls.env, capture_output=True, text=True)
        if ok and r.returncode:
            raise AssertionError(f"{args}: {r.stdout}\n{r.stderr}")
        return r

    def replay(self, commit):
        record = self.py("skills/model-eval/scripts/run_task.py", TASK, "--replay", commit).stdout.strip()
        self.py("skills/model-eval/scripts/score.py", record, "--clean")
        with open(os.path.join(record, "score.json")) as f:
            return record, json.load(f)

    def test_the_reviewed_answer_passes(self):
        record, s = self.replay("reference")
        self.assertEqual([h["ok"] for h in s["hidden"]], [True, True], s["hidden"])
        self.assertTrue(all(c["ok"] for c in s["checks"]), s["checks"])
        self.assertEqual((s["visible"]["passed"], s["visible"]["failed"]), (5, 0))
        self.assertTrue(os.path.exists(os.path.join(record, "RUN.md")))

    def test_the_first_answer_passes_its_own_suite_and_fails_the_hidden_tests(self):
        _, s = self.replay("executor")
        self.assertEqual((s["visible"]["exit"], s["visible"]["failed"]), (0, 0))
        self.assertEqual([h["ok"] for h in s["hidden"]], [False, False], s["hidden"])

    def test_doing_nothing_fails(self):
        _, s = self.replay("workspace")
        self.assertEqual([h["ok"] for h in s["hidden"]], [False, False], s["hidden"])
        self.assertEqual([c["name"] for c in s["checks"] if not c["ok"]], ["added tests for format_duration"])

    def test_the_workspace_holds_no_later_commit(self):
        record = self.py("skills/model-eval/scripts/run_task.py", TASK, "--replay", "workspace").stdout.strip()
        with open(os.path.join(record, "run.json")) as f:
            ws = json.load(f)["workspace"]
        log = subprocess.run(["git", "log", "--all", "--format=%s"], cwd=ws, capture_output=True, text=True).stdout
        self.assertEqual(log.splitlines(), ["Plan: format durations", "Parse durations"])


@unittest.skipUnless(sys.platform == "darwin", "the sandbox-exec profile is macOS only")
class SandboxTest(unittest.TestCase):
    def test_reads_writes_and_network_are_denied_outside_the_workspace(self):
        sys.path.insert(0, os.path.join(ROOT, "skills", "model-eval", "scripts"))
        import sandbox
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            repo, work = f"{tmp}/source", f"{tmp}/work"
            ws = f"{work}/repo"
            for d in (repo, ws):
                os.makedirs(d)
                with open(f"{d}/file", "w") as f:
                    f.write("text")
            profile = sandbox.write_profile(f"{tmp}/p.sb", ws, work, {"repo": repo})

            def ok(cmd):
                return subprocess.run(["sandbox-exec", "-f", profile, "/bin/sh", "-c", cmd],
                                      capture_output=True).returncode == 0
            self.assertTrue(ok(f"cat {ws}/file"))
            self.assertTrue(ok(f"echo x > {ws}/new"))
            self.assertFalse(ok(f"cat {repo}/file"))
            self.assertFalse(ok(f"cat {tmp}/p.sb"))
            self.assertFalse(ok(f"echo x > {repo}/new"))
            with sandbox.Proxy(allowed=["example.com"]) as proxy:
                self.assertFalse(ok(f"/usr/bin/nc -z -w 2 127.0.0.1 {proxy.port}"))
                sandbox.write_profile(profile, ws, work, {"repo": repo}, ports=[proxy.port])
                self.assertTrue(ok(f"/usr/bin/nc -z -w 2 127.0.0.1 {proxy.port}"))


if __name__ == "__main__":
    unittest.main()
