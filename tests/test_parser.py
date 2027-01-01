import unittest

from zwoz import nodes
from zwoz.errors import ParseError
from zwoz.parser import parse


class ParserTest(unittest.TestCase):
    def test_multiplication_binds_tighter_than_addition(self):
        program = parse("1 + 2 * 3;")
        expr = program.statements[0].expr
        self.assertEqual(expr.op, "+")
        self.assertEqual(expr.right.op, "*")

    def test_power_is_right_associative(self):
        program = parse("2 ** 3 ** 2;")
        expr = program.statements[0].expr
        self.assertEqual(expr.op, "**")
        self.assertEqual(expr.right.op, "**")

    def test_and_binds_tighter_than_or(self):
        program = parse("a && b || c;")
        expr = program.statements[0].expr
        self.assertIsInstance(expr, nodes.Logical)
        self.assertEqual(expr.op, "||")
        self.assertEqual(expr.left.op, "&&")

    def test_let_and_assignment(self):
        program = parse("let x = 1; x += 2; xs[0] = 3;")
        let, assign, index_assign = program.statements
        self.assertIsInstance(let, nodes.Let)
        self.assertEqual(let.name, "x")
        self.assertEqual(assign.op, "+=")
        self.assertIsInstance(assign.target, nodes.Variable)
        self.assertIsInstance(index_assign.target, nodes.Index)

    def test_function_declaration_and_calls(self):
        program = parse("fn add(a, b) { return a + b; }")
        decl = program.statements[0]
        self.assertIsInstance(decl, nodes.FnDecl)
        self.assertEqual(decl.name, "add")
        self.assertEqual(decl.params, ["a", "b"])

    def test_control_flow_nodes(self):
        program = parse(
            "if x { print(1); } else if y { print(2); } else { print(3); }"
            "while x { break; }"
            "for i in xs { continue; }"
        )
        if_stmt, while_stmt, for_stmt = program.statements
        self.assertIsInstance(if_stmt, nodes.If)
        self.assertIsInstance(if_stmt.else_branch, nodes.If)
        self.assertIsInstance(while_stmt, nodes.While)
        self.assertIsInstance(for_stmt, nodes.For)
        self.assertEqual(for_stmt.var, "i")

    def test_list_and_dict_literals(self):
        program = parse('let xs = [1, 2, 3,]; let d = {"a": 1, "b": 2};')
        let_xs, let_d = program.statements
        self.assertEqual(len(let_xs.value.items), 3)
        self.assertEqual(len(let_d.value.pairs), 2)

    def test_anonymous_function(self):
        program = parse("let f = fn(x) { return x; };")
        self.assertIsInstance(program.statements[0].value, nodes.FuncExpr)

    def test_missing_semicolon_at_eof_is_eof_error(self):
        with self.assertRaises(ParseError) as cm:
            parse("let x = 1")
        self.assertTrue(cm.exception.at_eof)

    def test_unclosed_block(self):
        with self.assertRaises(ParseError):
            parse("if true { print(1);")

    def test_invalid_assignment_target(self):
        with self.assertRaises(ParseError):
            parse("1 = 2;")
        with self.assertRaises(ParseError):
            parse("f() = 2;")

    def test_missing_expression(self):
        with self.assertRaises(ParseError):
            parse("let x = ;")


if __name__ == "__main__":
    unittest.main()
