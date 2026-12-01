import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.hw3 import chat
from src.hw3.bridge import prepare_launcher

class ChatTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / "results/hw3/test_runs"
        base.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "paper").mkdir()
        (self.root / "paper/indicators_table.md").write_text("test input")
        self.sdk = self.root / "sdk"
        (self.sdk / "bin").mkdir(parents=True)
        (self.sdk / "bin/ai4science.py").write_text("def main(argv): return 0")
        self.launch = Mock(return_value=0)
        self.profile = Mock(return_value=(SimpleNamespace(main=self.launch),
                                         self.sdk / "bin/ai4science.py"))
        self.addCleanup(patch.stopall)
        patch.object(chat, "ROOT", self.root).start()
        patch.object(chat, "prepare_launcher", self.profile).start()

    def invoke(self, question=None, terminal=True):
        args = ["--sdk-home", str(self.sdk)]
        if question is not None:
            args.append(question)
        with patch.object(sys.stdin, "isatty", return_value=terminal):
            return chat.main(args)

    def test_free_question_is_forwarded_and_journaled(self):
        question = "Какие показатели реагируют на обработку почвы?"
        self.assertEqual(self.invoke(question), 0)
        self.assertEqual(self.launch.call_args.args[0][-2:], ["run", question])
        folder = next((self.root / "results/hw3/runs").iterdir())
        state = json.loads((folder / "session.json").read_text())
        self.assertEqual(state["question"], question)
        self.assertEqual(state["status"], "closed")

    def test_dialogue_uses_native_session_and_unique_folder(self):
        self.invoke()
        self.invoke()
        self.assertNotIn("run", self.launch.call_args.args[0])
        self.assertEqual(self.launch.call_args.args[0][-2:], ["--mode", "auto"])
        self.assertEqual(len(list((self.root / "results/hw3/runs").iterdir())), 2)

    def test_missing_terminal_and_empty_question_are_rejected(self):
        for question in (None, "   "):
            with self.assertRaises(SystemExit) as exc:
                self.invoke(question, terminal=False)
            self.assertEqual(exc.exception.code, 2)
        self.profile.assert_not_called()

    def test_failure_and_interruption_remain_in_journal(self):
        self.launch.return_value = 7
        self.assertEqual(self.invoke("Сколько показателей?"), 7)
        self.launch.side_effect = KeyboardInterrupt
        self.assertEqual(self.invoke("Сколько показателей?"), 130)
        states = [json.loads(p.read_text()) for p in
                  (self.root / "results/hw3/runs").glob("*/session.json")]
        self.assertEqual({s["status"] for s in states}, {"failed", "interrupted"})

    def test_regular_question_clears_fault_injection(self):
        with patch.dict("os.environ", {"HW3_INJECT_DROP": "1"}):
            self.invoke("Сколько показателей?")
            import os
            self.assertNotIn("HW3_INJECT_DROP", os.environ)
            self.assertEqual(os.environ["HW3_ATTEMPT"], "0")

    def test_profile_connects_only_project_mcp(self):
        import os
        import tempfile
        cwd, tempdir = Path.cwd(), tempfile.tempdir
        try:
            with patch.dict(os.environ):
                folder = self.root / "profile"
                prepare_launcher(self.sdk, folder, instructions="Test instructions")
                recipe = json.loads((folder / "recipe.json").read_text())
                self.assertEqual(recipe["instructions"], "Test instructions")
                self.assertEqual(len(recipe["extensions"]), 1)
                self.assertEqual(recipe["extensions"][0]["args"],
                                 ["-B", "-m", "src.hw3.server"])
                self.assertEqual(os.environ["HW3_RUN_DIR"], str(folder))
        finally:
            os.chdir(cwd)
            tempfile.tempdir = tempdir

    def test_profile_cannot_write_outside_hw3_results(self):
        with self.assertRaises(ValueError):
            prepare_launcher(self.sdk, ROOT / "paper")

if __name__ == "__main__":
    unittest.main()
