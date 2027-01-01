"""Tests for the Zwoz -> JavaScript transpiler, the JS runtime behavior
(executed under Node when available), the `zwoz web` build, the 3D
headless run, and the playground server endpoints."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

import zwoz
from zwoz import cli
from zwoz.errors import ZwozError
from zwoz.transpiler import TranspileError, transpile_source

NODE = shutil.which("node")
WEBASSETS = Path(zwoz.__file__).parent / "webassets"
RUNTIME_JS = (WEBASSETS / "zwoz_runtime.js").read_text(encoding="utf-8")


def run_node(zwoz_source: str, prefix_js: str = "", suffix_js: str = "") -> subprocess.CompletedProcess:
    """Transpile a Zwoz program and run it (with the JS runtime) under Node."""
    combined = RUNTIME_JS + "\n;\n" + prefix_js + "\n" + transpile_source(zwoz_source) + suffix_js
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "prog.js"
        script.write_text(combined, encoding="utf-8")
        return subprocess.run(
            [NODE, str(script)], capture_output=True, text=True, timeout=30
        )


class TranspileStructureTest(unittest.TestCase):
    def test_program_shape(self):
        js = transpile_source("print(1 + 2);")
        self.assertIn("function __zwoz_main()", js)
        self.assertIn("__zrunmain(__zwoz_main);", js)
        self.assertIn('__zbinop("+", 1, 2', js)

    def test_return_outside_function_is_compile_error(self):
        with self.assertRaises(TranspileError):
            transpile_source("return 1;")

    def test_file_import_rejected_in_web_build(self):
        with self.assertRaisesRegex(TranspileError, "not supported in the web build"):
            transpile_source('import "./lib.zw" as lib;')

    def test_builtin_imports_allowed(self):
        js = transpile_source('import "game3d" as g; import "math" as m; print(m.sqrt(4));')
        self.assertIn('__zimport("game3d"', js)
        self.assertIn('__zimport("math"', js)


@unittest.skipUnless(NODE, "node not available")
class TranspilerSemanticsTest(unittest.TestCase):
    def run_ok(self, source: str) -> str:
        result = run_node(source)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_fib_and_comprehension(self):
        out = self.run_ok("""
            fn fib(n) { if n < 2 { return n; } return fib(n-1) + fib(n-2); }
            print(fib(10));
            print([x * x for x in range(5) if x % 2 == 0]);
        """)
        self.assertEqual(out, "55\n[0, 4, 16]\n")

    def test_classes_super_and_str(self):
        out = self.run_ok("""
            class Animal {
                fn init(name) { self.name = name; }
                fn speak() { return "..."; }
                fn str() { return self.name + " says " + self.speak(); }
            }
            class Dog extends Animal {
                fn speak() { return "woof " + super.speak(); }
            }
            let rex = Dog("Rex");
            print(rex);
            rex.name = "Max";
            print(rex.name, rex.speak());
        """)
        self.assertEqual(out, "Rex says woof ...\nMax woof ...\n")

    def test_super_init_first_statement(self):
        out = self.run_ok("""
            class Base { fn init(v) { self.v = v; } }
            class Child extends Base { fn init(v) { super.init(v * 2); } }
            print(Child(21).v);
        """)
        self.assertEqual(out, "42\n")

    def test_exceptions_and_finally(self):
        out = self.run_ok("""
            try { throw {"code": 7}; } catch e { print(e.code * 2); } finally { print("fin"); }
            try { let xs = [1]; print(xs[9]); } catch e { print(e.type); }
        """)
        self.assertEqual(out, "14\nfin\nZwozRuntimeError\n")

    def test_interpolation_methods_and_truthiness(self):
        out = self.run_ok("""
            let name = "zwoz";
            print("hi $name ${1 + 2} $$");
            print("a,b,c".split(",").join("-"), [3,1,2].sort());
            print(0 ? "zero-truthy" : "zero-falsey", "" ? "empty-truthy" : "empty-falsey");
        """)
        self.assertEqual(out, "hi zwoz 3 $\na-b-c [1, 2, 3]\nzero-truthy empty-truthy\n")

    def test_const_assignment_error(self):
        result = run_node("const X = 1; X = 2;")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot assign to constant 'X'", result.stderr)

    def test_undefined_variable_error(self):
        result = run_node("print(nope);")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("undefined variable 'nope'", result.stderr)

    def test_math_json_random_modules(self):
        out = self.run_ok("""
            import "math" as m;
            import "json" as j;
            import "random" as r;
            print(m.sqrt(81), m.gcd(12, 18));
            print(j.loads("{\\"a\\": [1, true]}").a[1]);
            r.seed(42);
            let first = r.randint(1, 1000000);
            r.seed(42);
            print(first == r.randint(1, 1000000));
        """)
        self.assertEqual(out, "9 6\ntrue\ntrue\n")


@unittest.skipUnless(NODE, "node not available")
class Web3dHeadlessTest(unittest.TestCase):
    def test_game3d_program_runs_with_stubbed_renderer(self):
        zwoz3d_js = (WEBASSETS / "zwoz3d.js").read_text(encoding="utf-8")
        prefix = (
            """
        globalThis.window = globalThis;
        globalThis.devicePixelRatio = 1;
        globalThis.innerWidth = 800; globalThis.innerHeight = 600;
        const __listeners = {};
        globalThis.addEventListener = (t, fn) => { (__listeners[t] = __listeners[t] || []).push(fn); };
        globalThis.removeEventListener = () => {};
        function __fakeCanvas() {
          return { style: {}, setAttribute() {}, addEventListener() {}, remove() {},
                   getBoundingClientRect: () => ({ left: 0, top: 0 }) };
        }
        globalThis.document = {
          getElementById: () => ({ clientWidth: 800, clientHeight: 600, appendChild() {}, querySelector: () => null }),
          body: { appendChild() {}, querySelector: () => null },
        };
        let __rafCb = null;
        globalThis.requestAnimationFrame = (cb) => { __rafCb = cb; return 1; };
        globalThis.cancelAnimationFrame = () => { __rafCb = null; };
        const THREE = require(%r);
        globalThis.THREE = THREE;
        THREE.WebGLRenderer = class { constructor() { this.domElement = __fakeCanvas(); } setPixelRatio() {} setSize() {} render() {} };
        """ % str(WEBASSETS / "three.min.js")
            + "\n;\n"
            + zwoz3d_js
        )
        suffix = """
        for (let i = 0; i < 5; i++) { const cb = __rafCb; __rafCb = null; if (cb) cb(1000 + i * 16.7); }
        (__listeners.keydown || []).forEach(f => f({ code: "ArrowRight" }));
        for (let i = 0; i < 80; i++) { const cb = __rafCb; __rafCb = null; if (cb) cb(1200 + i * 16.7); }
        (__listeners.keyup || []).forEach(f => f({ code: "ArrowRight" }));
        for (let i = 0; i < 10; i++) { const cb = __rafCb; __rafCb = null; if (cb) cb(3000 + i * 16.7); }
        """
        source = """
            import "game3d" as g;
            g.setup({"background": [16, 18, 36]});
            g.ground(20, [36, 42, 64]);
            let hero = g.cube(1, [255, 122, 80]);
            hero.position = [0, 0.5, 0];
            let ticks = 0;
            g.on_tick(fn(dt, t) {
                ticks += 1;
                if g.key_down("right") { hero.move([dt * 6, 0, 0]); }
                if ticks == 90 { print("moved ${ticks} ticks"); }
            });
            g.run();
        """
        result = run_node(source, prefix_js=prefix, suffix_js=suffix)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("moved 90 ticks", result.stdout)


class WebBuildTest(unittest.TestCase):
    def test_web_command_builds_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "demo.zw"
            src.write_text('import "game3d" as g; g.setup(); print("hi");', encoding="utf-8")
            out = root / "site"
            code = cli.main(["web", str(src), "-o", str(out)])
            self.assertEqual(code, 0)
            for name in ("index.html", "game.js", "three.min.js", "zwoz_runtime.js", "zwoz3d.js"):
                self.assertTrue((out / name).is_file(), name)
            self.assertIn("__zwoz_main", (out / "game.js").read_text(encoding="utf-8"))

    def test_web_command_missing_file(self):
        code = cli.main(["web", "/nonexistent/nope.zw"])
        self.assertEqual(code, 66)


class PlaygroundServerTest(unittest.TestCase):
    def setUp(self):
        from zwoz.server import make_server

        self.server = make_server(0, "127.0.0.1")
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def _post_compile(self, source: str) -> dict:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/compile",
            data=json.dumps({"source": source}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_index_serves_playground_with_demo(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=10) as resp:
            body = resp.read().decode("utf-8")
        self.assertIn("Playground", body)
        self.assertIn("Gem Collector", body)

    def test_compile_ok_and_error(self):
        ok = self._post_compile("print(1);")
        self.assertTrue(ok["ok"])
        self.assertIn("__zwoz_main", ok["js"])
        bad = self._post_compile("let x = ;")
        self.assertFalse(bad["ok"])
        self.assertIn("ParseError", bad["error"])

    def test_asset_serving(self):
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/assets/zwoz3d.js", timeout=10
        ) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("game3d", resp.read().decode("utf-8")[:2000])


if __name__ == "__main__":
    unittest.main()
