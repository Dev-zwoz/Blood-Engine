import unittest

from zwoz.errors import LexError
from zwoz.lexer import TokenType, tokenize


def types(source):
    return [t.type for t in tokenize(source)]


class LexerTest(unittest.TestCase):
    def test_numbers_and_operators(self):
        tokens = tokenize("42 + 3.5")
        self.assertEqual(
            [t.type for t in tokens],
            [TokenType.INT, TokenType.PLUS, TokenType.FLOAT, TokenType.EOF],
        )
        self.assertEqual(tokens[0].value, 42)
        self.assertEqual(tokens[2].value, 3.5)

    def test_exponent_float(self):
        tokens = tokenize("1e3 2.5e-2")
        self.assertEqual(tokens[0].type, TokenType.FLOAT)
        self.assertEqual(tokens[0].value, 1000.0)
        self.assertAlmostEqual(tokens[1].value, 0.025)

    def test_new_keywords_and_punctuation(self):
        tokens = tokenize("class extends import as try catch finally throw super const a.b a ? b x -> y")
        self.assertEqual(
            [t.type for t in tokens[:-1]],
            [
                TokenType.CLASS, TokenType.EXTENDS, TokenType.IMPORT, TokenType.AS,
                TokenType.TRY, TokenType.CATCH, TokenType.FINALLY, TokenType.THROW,
                TokenType.SUPER, TokenType.CONST, TokenType.IDENT, TokenType.DOT,
                TokenType.IDENT, TokenType.IDENT, TokenType.QUESTION, TokenType.IDENT,
                TokenType.IDENT, TokenType.ARROW, TokenType.IDENT,
            ],
        )

    def test_string_interpolation_parts(self):
        (token,) = tokenize('"hi $name ${x + 1} $$"')[:-1]
        self.assertEqual(token.type, TokenType.STRING)
        self.assertEqual(
            token.value,
            [
                ("lit", "hi "),
                ("expr", "name", 1, 6),
                ("lit", " "),
                ("expr", "x + 1", 1, 13),
                ("lit", " $"),
            ],
        )
        (plain,) = tokenize('"no interp $$"')[:-1]
        self.assertEqual(plain.value, "no interp $")

    def test_keywords_vs_identifiers(self):
        tokens = tokenize("let letx fn iffy true false nil in")
        self.assertEqual(
            [t.type for t in tokens[:-1]],
            [
                TokenType.LET,
                TokenType.IDENT,
                TokenType.FN,
                TokenType.IDENT,
                TokenType.TRUE,
                TokenType.FALSE,
                TokenType.NIL,
                TokenType.IN,
            ],
        )

    def test_multi_char_operators(self):
        self.assertEqual(
            types("a **= b")[:3],
            [TokenType.IDENT, TokenType.POWER, TokenType.ASSIGN],
        )
        self.assertEqual(
            types("x += 1 == 2 && y != 3 || z <= 4")[:1], [TokenType.IDENT]
        )
        ops = [t for t in tokenize("+= == != <= >= && || **") if t.type is not TokenType.EOF]
        self.assertEqual(
            [t.value for t in ops], ["+=", "==", "!=", "<=", ">=", "&&", "||", "**"]
        )

    def test_string_escapes(self):
        tokens = tokenize(r'"a\nb\t\"q\"\\"')
        self.assertEqual(tokens[0].value, 'a\nb\t"q"\\')

    def test_comments(self):
        tokens = tokenize("1 // two\n+ /* three\nlines */ 2")
        self.assertEqual(
            [t.type for t in tokens],
            [TokenType.INT, TokenType.PLUS, TokenType.INT, TokenType.EOF],
        )
        self.assertEqual(tokens[1].line, 2)  # "+" after line comment
        self.assertEqual(tokens[2].line, 3)  # "2" after block comment spans a line

    def test_positions(self):
        tokens = tokenize("let x =\n  42;")
        int_token = tokens[3]
        self.assertEqual((int_token.line, int_token.col), (2, 3))

    def test_unterminated_string(self):
        with self.assertRaises(LexError) as cm:
            tokenize('"abc')
        self.assertEqual(cm.exception.line, 1)

    def test_invalid_escape(self):
        with self.assertRaises(LexError):
            tokenize(r'"a\q"')

    def test_unexpected_character(self):
        with self.assertRaises(LexError) as cm:
            tokenize("1 @ 2")
        self.assertIn("@", cm.exception.message)

    def test_unterminated_block_comment(self):
        with self.assertRaises(LexError):
            tokenize("/* never ends")


if __name__ == "__main__":
    unittest.main()
