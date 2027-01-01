import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def cli(*args, stdin=None):
    return subprocess.run(
        [sys.executable, "-m", "zwoz", *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=ENV,
        input=stdin,
        timeout=30,
    )


class CliTest(unittest.TestCase):
    def write_program(self, source):
        fd, path = tempfile.mkstemp(suffix=".zw")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(source)
        self.addCleanup(lambda: os.unlink(path))
        return path

    def test_run_program(self):
        path = self.write_program('print("hello", 1 + 2);\n')
        result = cli("run", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "hello 3\n")

    def test_run_shorthand_and_script_args(self):
        path = self.write_program("print(args());\n")
        result = cli(path, "--", "a", "b")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '["a", "b"]\n')

    def test_check_ok(self):
        path = self.write_program("let x = 1;\n")
        result = cli("check", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OK", result.stdout)

    def test_check_syntax_error_exit_65(self):
        path = self.write_program("let x = ;\n")
        result = cli("check", path)
        self.assertEqual(result.returncode, 65)
        self.assertIn("ParseError", result.stderr)

    def test_runtime_error_exit_70(self):
        path = self.write_program("print(undefined_name);\n")
        result = cli(path)
        self.assertEqual(result.returncode, 70)
        self.assertIn("ZwozRuntimeError", result.stderr)

    def test_missing_file_exit_66(self):
        result = cli("run", "definitely/not/here.zw")
        self.assertEqual(result.returncode, 66)

    def test_version_and_help(self):
        result = cli("--version")
        self.assertEqual(result.returncode, 0)
        self.assertTrue(result.stdout.startswith("zwoz "))
        result = cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Usage", result.stdout)

    def test_exit_builtin_sets_code(self):
        path = self.write_program("exit(7);\n")
        result = cli("run", path)
        self.assertEqual(result.returncode, 7)

    def test_repl_evaluates_lines_and_multiline_fn(self):
        result = cli(
            "repl",
            stdin="1 + 2\nlet x = 40;\nx + 2\nfn f(a) {\nreturn a * 3;\n}\nf(7)\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("3", result.stdout)
        self.assertIn("42", result.stdout)
        self.assertIn("21", result.stdout)

    def test_repl_recovers_from_error(self):
        result = cli("repl", stdin="print(nope);\n1 + 1\n")
        self.assertEqual(result.returncode, 0)
        self.assertIn("2", result.stdout)
        self.assertIn("undefined variable", result.stderr)


if __name__ == "__main__":
    unittest.main()
