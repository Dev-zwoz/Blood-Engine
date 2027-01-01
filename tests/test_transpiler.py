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
    def _prefix_js(self) -> str:
        """DOM stubs + real Three.js (fake renderer) + zwoz3d.js, as JS source."""
        zwoz3d_js = (WEBASSETS / "zwoz3d.js").read_text(encoding="utf-8")
        return (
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

    @staticmethod
    def _pump_js(frames: int, start_ms: int) -> str:
        return (
            "for (let i = 0; i < %d; i++) "
            "{ const cb = __rafCb; __rafCb = null; if (cb) cb(%d + i * 16.7); }\n"
            % (frames, start_ms)
        )

    def test_game3d_program_runs_with_stubbed_renderer(self):
        suffix = (
            self._pump_js(5, 1000)
            + '(__listeners.keydown || []).forEach(f => f({ code: "ArrowRight" }));\n'
            + self._pump_js(80, 1200)
            + '(__listeners.keyup || []).forEach(f => f({ code: "ArrowRight" }));\n'
            + self._pump_js(10, 3000)
        )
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
        result = run_node(source, prefix_js=self._prefix_js(), suffix_js=suffix)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("moved 90 ticks", result.stdout)

    def test_mesh_and_rigging_headless(self):
        suffix = """
        const scene = globalThis.__zwozScene;
        if (!scene) throw new Error("no scene exposed");
        let meshes = [], skinned = [];
        scene.traverse(o => { if (o.isMesh) meshes.push(o); if (o.isSkinnedMesh) skinned.push(o); });
        const tri = meshes.find(m => m.geometry.attributes.position.count === 3 && m.geometry.index.count === 3);
        if (!tri) throw new Error("custom mesh not found");
        const wire = meshes.find(m => m.material && m.material.wireframe);
        if (!wire) throw new Error("wireframe mesh not found");
        if (skinned.length !== 2) throw new Error("expected 2 skinned meshes, got " + skinned.length);
        for (const s of skinned) {
          if (s.skeleton.bones.length !== 3) throw new Error("expected 3 bones");
          if (!s.geometry.attributes.skinIndex) throw new Error("missing skinIndex");
          const w = s.geometry.attributes.skinWeight.array;
          for (let i = 0; i < w.length; i += 4) {
            if (Math.abs(w[i] + w[i+1] + w[i+2] + w[i+3] - 1) > 1e-4) throw new Error("weights not normalized");
          }
        }
        const s0 = skinned[0];
        s0.skeleton.update();
        const before = Array.from(s0.skeleton.boneMatrices.slice(0, 32));
        s0.skeleton.bones[1].rotation.y += 0.5;
        scene.updateMatrixWorld(true);
        s0.skeleton.update();
        const after = Array.from(s0.skeleton.boneMatrices.slice(0, 32));
        if (JSON.stringify(before) === JSON.stringify(after)) throw new Error("bone matrices did not change");
        console.log("RIGOK");
        """
        source = """
            import "game3d" as g;
            g.setup();
            let tri = g.mesh([[0,0,0],[1,0,0],[0,1,0]], [[0,1,2]], [255, 80, 80]);
            let cap = g.capsule(0.2, 0.5, [10, 20, 30]);
            let wire = g.cube(1, [0, 255, 0]);
            wire.wireframe = true;
            let root = g.bone("root");
            let mid = g.bone("mid", root);
            mid.position = [1, 0, 0];
            let tip = g.bone("tip", mid);
            tip.position = [1, 0, 0];
            let rig = g.rig(root);
            print(rig.bone_names());
            let skin = g.skin_auto(rig, [[0,0,0],[1,0,0],[2,0,0],[0,1,0],[1,1,0],[2,1,0]], [[0,1,4],[0,4,3],[1,2,5],[1,5,4]], [120, 200, 255]);
            let skin2 = g.skin(rig, [[0,0,0],[1,0,0],[0,1,0]], [[0,1,2]], [[[root, 1]], [[mid, 1]], [["tip", 1]]], [255, 200, 90]);
            print("built");
        """
        result = run_node(source, prefix_js=self._prefix_js(), suffix_js=suffix)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('["root", "mid", "tip"]', result.stdout)
        self.assertIn("RIGOK", result.stdout)

    def test_rigged_hero_demo_runs_headless(self):
        demo = (WEBASSETS / "demos" / "rigged_hero.zw").read_text(encoding="utf-8")
        suffix = (
            self._pump_js(90, 1000)
            + """
        const scene = globalThis.__zwozScene;
        let skinned = 0, meshes = 0, bones = 0;
        scene.traverse(o => { if (o.isSkinnedMesh) skinned++; if (o.isMesh) meshes++; if (o.isBone) bones++; });
        console.log("DEMOSTATS meshes=" + meshes + " skinned=" + skinned + " bones=" + bones);
        """
        )
        result = run_node(demo, prefix_js=self._prefix_js(), suffix_js=suffix)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Hero bones:", result.stdout)
        self.assertIn("skinned=1", result.stdout)
        self.assertIn("bones=14", result.stdout)


    def test_human_model_demo_runs_headless(self):
        demo = (WEBASSETS / "demos" / "human_model.zw").read_text(encoding="utf-8")
        suffix = (
            self._pump_js(150, 1000)
            + """
        const scene = globalThis.__zwozScene;
        let meshes = 0, bones = 0;
        scene.traverse(o => { if (o.isMesh) meshes++; if (o.isBone) bones++; });
        console.log("HUMANSTATS meshes=" + meshes + " bones=" + bones);
        """
        )
        result = run_node(demo, prefix_js=self._prefix_js(), suffix_js=suffix)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("11 bones each", result.stdout)
        self.assertIn("bones=33", result.stdout)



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

    def test_demos_listing_and_source(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/demos", timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertIn("gem_collector", data["demos"])
        self.assertIn("rigged_hero", data["demos"])
        self.assertIn("human_model", data["demos"])
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/demo/rigged_hero", timeout=10
        ) as resp:
            body = resp.read().decode("utf-8")
        self.assertIn("g.rig(", body)
        self.assertIn("skin_auto", body)

    def test_asset_serving(self):
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/assets/zwoz3d.js", timeout=10
        ) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("game3d", resp.read().decode("utf-8")[:2000])
    def test_no_cache_and_versioned_assets(self):
        # Regression: a browser-cached stale zwoz3d.js_once caused
        # "module 'game3d' has no attribute 'mesh'" in the playground.
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/assets/zwoz3d.js", timeout=10
        ) as resp:
            self.assertIn("no-cache", resp.headers.get("Cache-Control", ""))
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=10) as resp:
            body = resp.read().decode("utf-8")
        self.assertIn(f"zwoz3d.js?v={zwoz.__version__}", body)
        self.assertIn(f'__zwozRuntimeVersion !== "{zwoz.__version__}"', body)
        runtime = (WEBASSETS / "zwoz_runtime.js").read_text(encoding="utf-8")
        self.assertIn(f'__zwozRuntimeVersion = "{zwoz.__version__}"', runtime)
        page = (WEBASSETS / "page.html").read_text(encoding="utf-8")
        self.assertIn(f"zwoz3d.js?v={zwoz.__version__}", page)


class DemoSyncTest(unittest.TestCase):
    def test_bundled_demos_match_examples_web(self):
        repo_root = Path(__file__).resolve().parent.parent
        for name in ("gem_collector.zw", "rigged_hero.zw", "human_model.zw"):
            bundled = (WEBASSETS / "demos" / name).read_text(encoding="utf-8")
            example = (repo_root / "examples_web" / name).read_text(encoding="utf-8")
            self.assertEqual(bundled, example, f"{name} copies drifted apart")


if __name__ == "__main__":
    unittest.main()
