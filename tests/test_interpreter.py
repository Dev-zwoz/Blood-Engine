import io
import unittest

from zwoz.errors import ZwozRuntimeError
from zwoz.interpreter import ExitSignal, interpret


def run(source, input_lines=None, script_args=None):
    out = io.StringIO()
    provider = None
    if input_lines is not None:
        lines = iter(input_lines)
        provider = lambda prompt: next(lines, "")
    interpret(source, output=out, input_provider=provider, script_args=script_args)
    return out.getvalue()


class InterpreterTest(unittest.TestCase):
    def test_arithmetic_and_precedence(self):
        out = run("print(1 + 2 * 3, (1 + 2) * 3, 7 / 2, 7 % 3, 2 ** 3 ** 2, -5 + 2);")
        self.assertEqual(out, "7 9 3.5 1 512 -3\n")

    def test_comparison_and_logic(self):
        out = run("print(1 < 2, 2 <= 2, 3 > 4, 1 == 1.0, 1 == true, \"a\" != \"b\");")
        self.assertEqual(out, "true true false true false true\n")
        out = run("print(true && false, true || false, !nil, !0);")
        self.assertEqual(out, "false true true false\n")

    def test_only_false_and_nil_are_falsey(self):
        out = run(
            'if 0 { print("zero"); } if "" { print("empty"); }'
            'if nil { print("bad"); } else { print("nil branch"); }'
        )
        self.assertEqual(out, "zero\nempty\nnil branch\n")

    def test_short_circuit_skips_rhs(self):
        out = run(
            'fn side() { print("called"); return true; }'
            "print(false && side(), true || side());"
        )
        self.assertEqual(out, "false true\n")

    def test_string_operations(self):
        out = run('let s = "ab" * 3; print(s, len(s), s[0], s[-1], "x" + "y");')
        self.assertEqual(out, "ababab 6 a b xy\n")

    def test_variables_scope_and_shadowing(self):
        out = run(
            "let x = 1;"
            "{ let x = 2; print(x); }"
            "print(x);"
            "{ x = 5; }"
            "print(x);"
        )
        self.assertEqual(out, "2\n1\n5\n")

    def test_compound_assignment(self):
        out = run("let x = 10; x += 5; x -= 3; x *= 2; x /= 4; x %= 4; print(x);")
        self.assertEqual(out, "2.0\n")

    def test_if_else_chain(self):
        out = run(
            "for i in range(1, 7) {"
            ' if i == 1 { print("one"); } else if i == 2 { print("two"); }'
            ' else { print("many"); } }'
        )
        self.assertEqual(out, "one\ntwo\nmany\nmany\nmany\nmany\n")

    def test_while_break_continue(self):
        out = run(
            "let i = 0; let total = 0;"
            "while true {"
            "  i += 1;"
            "  if i == 3 { continue; }"
            "  if i > 5 { break; }"
            "  total += i;"
            "}"
            "print(total);"
        )
        self.assertEqual(out, "12\n")  # 1 + 2 + 4 + 5

    def test_for_over_list_string_dict(self):
        out = run('for c in "ab" { print(c); }')
        self.assertEqual(out, "a\nb\n")
        out = run('let d = {"x": 1, "y": 2}; for k in d { print(k, d[k]); }')
        self.assertEqual(out, "x 1\ny 2\n")

    def test_recursion(self):
        out = run(
            "fn fib(n) { if n < 2 { return n; } return fib(n - 1) + fib(n - 2); }"
            "print(fib(10));"
        )
        self.assertEqual(out, "55\n")

    def test_closures_capture_and_mutate(self):
        out = run(
            "fn make_counter(start) {"
            "  let n = start;"
            "  return fn() { n += 1; return n; };"
            "}"
            "let c = make_counter(10);"
            "print(c(), c(), c());"
        )
        # note: n += 1 inside the closure uses compound assignment
        self.assertEqual(out, "11 12 13\n")

    def test_higher_order_functions(self):
        out = run(
            "fn apply(f, x) { return f(x); }"
            "print(apply(fn(v) { return v * 2; }, 21));"
        )
        self.assertEqual(out, "42\n")

    def test_lists(self):
        out = run(
            "let xs = [1, 2, 3];"
            "push(xs, 4);"
            "xs[0] = 99;"
            "print(xs, len(xs), xs[-1]);"
            "print(pop(xs), xs);"
        )
        self.assertEqual(out, "[99, 2, 3, 4] 4 4\n4 [99, 2, 3]\n")

    def test_dicts(self):
        out = run('let d = {"a": 1}; d["b"] = 2; print(d, len(d), d["a"]);')
        self.assertEqual(out, '{"a": 1, "b": 2} 2 1\n')
        with self.assertRaises(ZwozRuntimeError):
            run('let d = {}; print(d["missing"]);')

    def test_builtins(self):
        out = run(
            'print(type(1), type(1.5), type("s"), type(true), type(nil), type([]), type({}));'
            'print(str(42), int("17"), int(3.9), float("2.5"), abs(-7), min(3, 1, 2), max([5, 9, 2]));'
            "print(range(3), range(2, 5), range(10, 0, -3));"
        )
        self.assertEqual(
            out,
            "int float string bool nil list dict\n"
            '42 17 3 2.5 7 1 9\n'
            "[0, 1, 2] [2, 3, 4] [10, 7, 4, 1]\n",
        )

    def test_input_builtin(self):
        out = run('let n = input("? "); print("hi", n);', input_lines=["Ada"])
        self.assertEqual(out, "hi Ada\n")

    def test_script_args_builtin(self):
        out = run("print(args());", script_args=["a", "--flag"])
        self.assertEqual(out, '["a", "--flag"]\n')

    def test_exit_builtin(self):
        with self.assertRaises(ExitSignal) as cm:
            run("exit(3);")
        self.assertEqual(cm.exception.code, 3)

    def test_deep_equality(self):
        out = run("print([1, [2, 3]] == [1, [2, 3]], [1] == [2], nil == nil, nil == false);")
        self.assertEqual(out, "true false true false\n")

    # -- errors ---------------------------------------------------------------
    def test_undefined_variable_error_has_position(self):
        with self.assertRaises(ZwozRuntimeError) as cm:
            run("let x = 1;\nprint(nope);")
        self.assertEqual(cm.exception.line, 2)
        self.assertIn("nope", cm.exception.message)

    def test_division_by_zero(self):
        with self.assertRaises(ZwozRuntimeError) as cm:
            run("print(1 / 0);")
        self.assertIn("division by zero", cm.exception.message)

    def test_call_non_function_and_arity(self):
        with self.assertRaises(ZwozRuntimeError):
            run("let x = 1; x();")
        with self.assertRaises(ZwozRuntimeError):
            run("fn f(a) { return a; } print(f(1, 2));")

    def test_index_out_of_range(self):
        with self.assertRaises(ZwozRuntimeError):
            run("let xs = [1]; print(xs[5]);")

    def test_break_outside_loop(self):
        with self.assertRaises(ZwozRuntimeError) as cm:
            run("break;")
        self.assertIn("break", cm.exception.message)

    def test_return_outside_function(self):
        with self.assertRaises(ZwozRuntimeError):
            run("return 1;")

    def test_type_errors(self):
        with self.assertRaises(ZwozRuntimeError):
            run('print("a" + 1);')
        with self.assertRaises(ZwozRuntimeError):
            run('print(1 < "a");')
        with self.assertRaises(ZwozRuntimeError):
            run("let xs = []; pop(xs);")

    def test_strings_are_immutable(self):
        with self.assertRaises(ZwozRuntimeError):
            run('let s = "abc"; s[0] = "x";')


if __name__ == "__main__":
    unittest.main()
