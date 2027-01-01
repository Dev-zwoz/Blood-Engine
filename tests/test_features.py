"""Tests for Zwoz 0.2 language features: classes, exceptions, interpolation,
methods, annotations, constants, modules, stdlib, comprehensions, ternary."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from zwoz.errors import ZwozRuntimeError
from zwoz.interpreter import Interpreter
from zwoz.parser import parse


def run(source: str, source_dir: Path | None = None) -> str:
    out = io.StringIO()
    interp = Interpreter(output=out, source_dir=source_dir or Path.cwd())
    interp.execute(parse(source))
    return out.getvalue()


class ClassTest(unittest.TestCase):
    def test_fields_methods_init(self):
        out = run("""
            class Point {
                fn init(x, y) { self.x = x; self.y = y; }
                fn sum() { return self.x + self.y; }
            }
            let p = Point(3, 4);
            print(p.sum(), p.x);
            p.x = 10;
            print(p.sum());
        """)
        self.assertEqual(out, "7 3\n14\n")

    def test_inheritance_and_super(self):
        out = run("""
            class Animal {
                fn speak() { return "..."; }
            }
            class Dog extends Animal {
                fn speak() { return "woof " + super.speak(); }
            }
            print(Dog().speak());
            print(Animal().speak());
        """)
        self.assertEqual(out, "woof ...\n...\n")

    def test_super_init_chaining(self):
        out = run("""
            class Base {
                fn init(v) { self.v = v; }
            }
            class Child extends Base {
                fn init(v) { super.init(v * 2); }
            }
            print(Child(21).v);
        """)
        self.assertEqual(out, "42\n")

    def test_str_method_display(self):
        out = run("""
            class Greeter {
                fn init(name) { self.name = name; }
                fn str() { return "hi " + self.name; }
            }
            print(Greeter("bob"));
            print("x ${Greeter("amy")} y");
        """)
        self.assertEqual(out, "hi bob\nx hi amy y\n")

    def test_missing_attribute_and_method_errors(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "no attribute"):
            run("class A { } let a = A(); print(a.nope);")
        with self.assertRaisesRegex(ZwozRuntimeError, "no attribute"):
            run("class A { } A.nope;")

    def test_class_without_init_rejects_args(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "expects 0"):
            run("class A { } let a = A(1);")

    def test_nested_instances_independent_fields(self):
        out = run("""
            class Counter {
                fn init() { self.n = 0; }
                fn inc() { self.n = self.n + 1; return self.n; }
            }
            let a = Counter();
            let b = Counter();
            a.inc(); a.inc();
            print(a.inc(), b.inc());
        """)
        self.assertEqual(out, "3 1\n")

    def test_super_outside_method_error(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "outside a method"):
            run("print(super);")

    def test_bound_method_stored(self):
        out = run("""
            class A {
                fn init(v) { self.v = v; }
                fn get() { return self.v; }
            }
            let a = A(9);
            let g = a.get;
            print(g());
        """)
        self.assertEqual(out, "9\n")


class ExceptionTest(unittest.TestCase):
    def test_throw_catch_value(self):
        out = run("""
            try { throw {"code": 7}; } catch e { print(e.code * 2); }
        """)
        self.assertEqual(out, "14\n")

    def test_finally_always_runs(self):
        out = run("""
            let log = [];
            try { throw "x"; } catch e { push(log, "catch"); } finally { push(log, "fin"); }
            try { push(log, "ok"); } finally { push(log, "fin2"); }
            print(log.join(","));
        """)
        self.assertEqual(out, "catch,fin,ok,fin2\n")

    def test_runtime_error_caught_as_dict(self):
        out = run("""
            try { let xs = [1]; print(xs[5]); }
            catch e { print(e.type, e.message.contains("index")); }
        """)
        self.assertEqual(out, "ZwozRuntimeError true\n")

    def test_uncaught_throw_errors(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "uncaught throw: boom"):
            run('throw "boom";')

    def test_try_without_catch_finally_reraises(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "uncaught throw"):
            run('try { throw "x"; } finally { print("f"); }')

    def test_finally_with_return(self):
        out = run("""
            fn f() {
                try { return 1; } finally { print("fin"); }
            }
            print(f());
        """)
        self.assertEqual(out, "fin\n1\n")

    def test_catch_without_name(self):
        out = run('try { throw 1; } catch { print("caught"); }')
        self.assertEqual(out, "caught\n")


class InterpolationTest(unittest.TestCase):
    def test_dollar_name_and_expr(self):
        out = run('let who = "world"; let n = 2; print("hi $who ${n + 1} $$ end");')
        self.assertEqual(out, "hi world 3 $ end\n")

    def test_nested_string_and_braces(self):
        out = run('fn f(s) { return s; } print("${f("}")}");')
        self.assertEqual(out, "}\n")

    def test_undefined_name_in_interp_errors(self):
        with self.assertRaises(ZwozRuntimeError):
            run('print("$missing");')


class TernaryComprehensionTest(unittest.TestCase):
    def test_ternary_branches_and_lazy(self):
        out = run("""
            print(true ? "yes" : "no");
            print(false ? "yes" : "no");
            print(false ? undefined_name : "lazy");
            let grade = 85 >= 90 ? "A" : 85 >= 80 ? "B" : "C";
            print(grade);
        """)
        self.assertEqual(out, "yes\nno\nlazy\nB\n")

    def test_list_comprehension(self):
        out = run("""
            print([x * x for x in range(5)]);
            print([x for x in range(10) if x % 3 == 0]);
            print([{"v": x} for x in [1, 2]]);
        """)
        self.assertEqual(out, "[0, 1, 4, 9, 16]\n[0, 3, 6, 9]\n[{\"v\": 1}, {\"v\": 2}]\n")


class ConstAndAnnotationTest(unittest.TestCase):
    def test_const_assignment_error(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "cannot assign to constant"):
            run("const X = 1; X = 2;")
        with self.assertRaisesRegex(ZwozRuntimeError, "cannot assign to constant"):
            run("const X = 1; X += 2;")

    def test_param_type_mismatch(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "type mismatch: expected int"):
            run('fn f(a: int) { return a; } print(f("s"));')

    def test_return_type_mismatch(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "type mismatch: expected string"):
            run('fn f() -> string { return 3; } print(f());')

    def test_class_type_annotation(self):
        out = run("""
            class P { }
            fn use(p: P) { return "ok"; }
            print(use(P()));
        """)
        self.assertEqual(out, "ok\n")
        with self.assertRaisesRegex(ZwozRuntimeError, "type mismatch"):
            run('class P { } fn use(p: P) { return 1; } use("nope");')

    def test_any_and_plain_annotations_pass(self):
        out = run('fn f(a: any) -> any { return a; } print(f([1]));')
        self.assertEqual(out, "[1]\n")

    def test_unknown_type_errors(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "unknown type"):
            run('fn f(a: Nope) { return a; } f(1);')


class MethodTest(unittest.TestCase):
    def test_string_methods(self):
        out = run("""
            print(" Hello ".trim().upper());
            print("hello".capitalize());
            print("a,b,c".split(",").join("-"));
            print(",".join(["x", "y"]));
            print("hello".replace("l", "L"));
            print("hello".starts_with("he"), "hello".ends_with("lo"), "hello".contains("ell"));
            print("hello".find("ll"), "hello".find("z"));
            print("abc".reverse());
            print("hello world".title());
        """)
        self.assertEqual(
            out,
            "HELLO\nHello\na-b-c\nx,y\nheLLo\ntrue true true\n2 -1\ncba\nHello World\n",
        )

    def test_string_method_errors(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "no attribute"):
            run('print("x".frobnicate());')
        with self.assertRaisesRegex(ZwozRuntimeError, "expects"):
            run('print("x".upper(1));')

    def test_list_methods(self):
        out = run("""
            let xs = [3, 1, 2];
            print(xs.sort());
            print(xs.map(fn(x) { return x * 10; }));
            print(xs.filter(fn(x) { return x > 1; }));
            print(xs.reduce(fn(a, b) { return a + b; }, 0));
            print(xs.reduce(fn(a, b) { return a + b; }));
            print(xs.contains(2), xs.includes(9), xs.index(1), xs.index(9));
            print(xs.join("+"));
            print(xs.reverse());
            xs.append(4);
            print(xs.push(5));
            print(xs.pop());
        """)
        # sort()/reverse() return new lists; append()/push() mutate and return the list.
        self.assertEqual(
            out,
            "[1, 2, 3]\n[30, 10, 20]\n[3, 2]\n6\n6\n"
            "true false 1 -1\n3+1+2\n[2, 1, 3]\n"
            "[3, 1, 2, 4, 5]\n5\n",
        )

    def test_list_method_errors(self):
        with self.assertRaisesRegex(ZwozRuntimeError, "empty list"):
            run("let xs = []; xs.pop();")
        with self.assertRaisesRegex(ZwozRuntimeError, "numbers or all strings"):
            run('print([1, "a"].sort());')

    def test_dict_member_and_dict_builtins(self):
        out = run("""
            let d = {"a": 1, "b": 2};
            print(d.a);
            d.c = 3;
            print(keys(d), values(d), items(d));
        """)
        self.assertEqual(out, "1\n[\"a\", \"b\", \"c\"] [1, 2, 3] [[\"a\", 1], [\"b\", 2], [\"c\", 3]]\n")

    def test_assert_builtin(self):
        self.assertEqual(run("assert(1 == 1); print(\"ok\");"), "ok\n")
        with self.assertRaisesRegex(ZwozRuntimeError, "assertion failed: nope"):
            run('assert(false, "nope");')


class ModuleTest(unittest.TestCase):
    def test_file_module_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "counter_mod.zw").write_text(
                "let n = 0;\nfn next() { n = n + 1; return n; }\nconst MARK = \"mod\";\n"
            )
            (root / "main.zw").write_text(
                'import "./counter_mod.zw" as a;\n'
                'import "./counter_mod.zw" as b;\n'
                "print(a.next(), b.next(), a.MARK);\n"
            )
            out = run((root / "main.zw").read_text(), source_dir=root)
            self.assertEqual(out, "1 2 mod\n")

    def test_nested_relative_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            (root / "sub" / "leaf.zw").write_text("fn val() { return 42; }\n")
            (root / "sub" / "mid.zw").write_text(
                'import "./leaf.zw" as leaf;\nfn get() { return leaf.val(); }\n'
            )
            (root / "main.zw").write_text(
                'import "./sub/mid.zw" as mid;\nprint(mid.get());\n'
            )
            out = run((root / "main.zw").read_text(), source_dir=root)
            self.assertEqual(out, "42\n")

    def test_missing_module_and_attribute_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ZwozRuntimeError, "cannot find module"):
                run('import "./ghost.zw" as g;', source_dir=Path(tmp))
            with self.assertRaisesRegex(ZwozRuntimeError, "no attribute"):
                run('import "math" as m; print(m.nope);', source_dir=Path(tmp))

    def test_builtin_stdlib(self):
        out = run("""
            import "math" as m;
            print(m.sqrt(81), m.floor(2.99), m.ceil(2.01), m.abs(-5), m.gcd(12, 18));
            print(m.pow(2, 10) == 1024, m.sin(0) == 0);
            import "json" as j;
            let v = j.loads("{\\"a\\": [1, true, null]}");
            print(v.a[0], v.a[1], v.a[2] == nil);
            print(j.dumps({"x": 1}));
            import "random" as r;
            r.seed(42);
            let first = r.randint(1, 1000000);
            r.seed(42);
            print(first == r.randint(1, 1000000), r.randint(1, 1) == 1);
            import "time" as t;
            print(t.now() > 0);
        """)
        self.assertEqual(
            out,
            "9.0 2.0 3.0 5 6\ntrue true\n1 true true\n"
            '{"x": 1}\ntrue true\ntrue\n',
        )

    def test_fs_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = run(
                """
                import "fs" as fs;
                fs.write("data.txt", "hello");
                print(fs.read("data.txt"));
                fs.append("data.txt", "!");
                print(fs.read("data.txt"), fs.exists("data.txt"), fs.is_file("data.txt"));
                print(fs.list_dir(".").contains("data.txt"));
                fs.remove("data.txt");
                print(fs.exists("data.txt"));
                """,
                source_dir=root,
            )
            self.assertEqual(out, "hello\nhello! true true\ntrue\nfalse\n")


if __name__ == "__main__":
    unittest.main()
