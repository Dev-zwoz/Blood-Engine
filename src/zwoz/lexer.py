"""Tokenizer for Zwoz: source text in, token list out."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from .errors import LexError


class TokenType(Enum):
    # Literals / names
    INT = auto()
    FLOAT = auto()
    STRING = auto()
    IDENT = auto()

    # Keywords
    LET = auto()
    FN = auto()
    IF = auto()
    ELSE = auto()
    WHILE = auto()
    FOR = auto()
    IN = auto()
    RETURN = auto()
    BREAK = auto()
    CONTINUE = auto()
    TRUE = auto()
    FALSE = auto()
    NIL = auto()
    CONST = auto()
    CLASS = auto()
    EXTENDS = auto()
    IMPORT = auto()
    AS = auto()
    TRY = auto()
    CATCH = auto()
    FINALLY = auto()
    THROW = auto()
    SUPER = auto()

    # Operators
    PLUS = auto()
    MINUS = auto()
    STAR = auto()
    SLASH = auto()
    PERCENT = auto()
    POWER = auto()  # **
    EQUAL_EQUAL = auto()
    BANG_EQUAL = auto()
    LESS = auto()
    LESS_EQUAL = auto()
    GREATER = auto()
    GREATER_EQUAL = auto()
    AND = auto()
    OR = auto()
    BANG = auto()
    ASSIGN = auto()  # =
    PLUS_ASSIGN = auto()  # +=
    MINUS_ASSIGN = auto()  # -=
    STAR_ASSIGN = auto()  # *=
    SLASH_ASSIGN = auto()  # /=
    PERCENT_ASSIGN = auto()  # %=

    # Punctuation
    LPAREN = auto()
    RPAREN = auto()
    LBRACE = auto()
    RBRACE = auto()
    LBRACKET = auto()
    RBRACKET = auto()
    COMMA = auto()
    COLON = auto()
    SEMICOLON = auto()
    QUESTION = auto()  # ?
    DOT = auto()  # . (member access)
    ARROW = auto()  # -> (return-type annotation)

    EOF = auto()


KEYWORDS = {
    "let": TokenType.LET,
    "fn": TokenType.FN,
    "if": TokenType.IF,
    "else": TokenType.ELSE,
    "while": TokenType.WHILE,
    "for": TokenType.FOR,
    "in": TokenType.IN,
    "return": TokenType.RETURN,
    "break": TokenType.BREAK,
    "continue": TokenType.CONTINUE,
    "true": TokenType.TRUE,
    "false": TokenType.FALSE,
    "nil": TokenType.NIL,
    "const": TokenType.CONST,
    "class": TokenType.CLASS,
    "extends": TokenType.EXTENDS,
    "import": TokenType.IMPORT,
    "as": TokenType.AS,
    "try": TokenType.TRY,
    "catch": TokenType.CATCH,
    "finally": TokenType.FINALLY,
    "throw": TokenType.THROW,
    "super": TokenType.SUPER,
}


@dataclass(frozen=True)
class Token:
    type: TokenType
    value: object  # int | float | str | None, depending on type
    line: int
    col: int

    def __repr__(self) -> str:  # keep test failures readable
        return f"Token({self.type.name}, {self.value!r}, {self.line}:{self.col})"


_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "\\": "\\",
    '"': '"',
    "'": "'",
    "0": "\0",
}

_MULTI_CHAR_OPS = [
    ("->", TokenType.ARROW),
    ("**", TokenType.POWER),
    ("==", TokenType.EQUAL_EQUAL),
    ("!=", TokenType.BANG_EQUAL),
    ("<=", TokenType.LESS_EQUAL),
    (">=", TokenType.GREATER_EQUAL),
    ("&&", TokenType.AND),
    ("||", TokenType.OR),
    ("+=", TokenType.PLUS_ASSIGN),
    ("-=", TokenType.MINUS_ASSIGN),
    ("*=", TokenType.STAR_ASSIGN),
    ("/=", TokenType.SLASH_ASSIGN),
    ("%=", TokenType.PERCENT_ASSIGN),
]

_SINGLE_CHAR_OPS = {
    "+": TokenType.PLUS,
    "-": TokenType.MINUS,
    "*": TokenType.STAR,
    "/": TokenType.SLASH,
    "%": TokenType.PERCENT,
    "<": TokenType.LESS,
    ">": TokenType.GREATER,
    "!": TokenType.BANG,
    "=": TokenType.ASSIGN,
    "(": TokenType.LPAREN,
    ")": TokenType.RPAREN,
    "{": TokenType.LBRACE,
    "}": TokenType.RBRACE,
    "[": TokenType.LBRACKET,
    "]": TokenType.RBRACKET,
    ",": TokenType.COMMA,
    ":": TokenType.COLON,
    ";": TokenType.SEMICOLON,
    "?": TokenType.QUESTION,
    ".": TokenType.DOT,
}


class Lexer:
    """Turns Zwoz source into a list of tokens ending with EOF."""

    def __init__(self, source: str):
        self.source = source
        self.pos = 0
        self.line = 1
        self.col = 1

    # -- low-level helpers -------------------------------------------------
    def _error(self, message: str, line: int | None = None, col: int | None = None):
        raise LexError(message, self.line if line is None else line, self.col if col is None else col)

    def _peek(self, offset: int = 0) -> str:
        idx = self.pos + offset
        return self.source[idx] if idx < len(self.source) else "\0"

    def _advance(self) -> str:
        ch = self._peek()
        self.pos += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def _match(self, expected: str) -> bool:
        if self._peek() != expected:
            return False
        self._advance()
        return True

    # -- main entry point --------------------------------------------------
    def tokenize(self) -> list[Token]:
        tokens: list[Token] = []
        while self._peek() != "\0":
            ch = self._peek()
            if ch in " \t\r\n":
                self._advance()
                continue
            if ch == "/" and self._peek(1) == "/":
                self._skip_line_comment()
                continue
            if ch == "/" and self._peek(1) == "*":
                self._skip_block_comment()
                continue

            line, col = self.line, self.col
            if ch.isdigit():
                tokens.append(self._number(line, col))
            elif ch == "_" or ch.isalpha():
                tokens.append(self._identifier(line, col))
            elif ch == '"':
                tokens.append(self._string(line, col))
            else:
                tokens.append(self._operator(line, col))
        tokens.append(Token(TokenType.EOF, None, self.line, self.col))
        return tokens

    # -- token kinds -------------------------------------------------------
    def _skip_line_comment(self) -> None:
        while self._peek() not in ("\n", "\0"):
            self._advance()

    def _skip_block_comment(self) -> None:
        line, col = self.line, self.col
        self._advance()  # /
        self._advance()  # *
        while self._peek() != "\0":
            if self._peek() == "*" and self._peek(1) == "/":
                self._advance()
                self._advance()
                return
            self._advance()
        self._error("unterminated block comment", line, col)

    def _number(self, line: int, col: int) -> Token:
        start = self.pos
        while self._peek().isdigit():
            self._advance()
        is_float = False
        if self._peek() == "." and self._peek(1).isdigit():
            is_float = True
            self._advance()
            while self._peek().isdigit():
                self._advance()
        if self._peek() in ("e", "E"):
            is_float = True
            self._advance()
            if self._peek() in ("+", "-"):
                self._advance()
            if not self._peek().isdigit():
                self._error("expected a digit in exponent", line, col)
            while self._peek().isdigit():
                self._advance()
        text = self.source[start : self.pos]
        if is_float:
            return Token(TokenType.FLOAT, float(text), line, col)
        return Token(TokenType.INT, int(text), line, col)

    def _identifier(self, line: int, col: int) -> Token:
        start = self.pos
        while self._peek() == "_" or self._peek().isalnum():
            self._advance()
        text = self.source[start : self.pos]
        return Token(KEYWORDS.get(text, TokenType.IDENT), text, line, col)

    def _string(self, line: int, col: int) -> Token:
        """Scan a string literal, honoring escapes and $ interpolation.

        Plain strings yield a `str` value. Strings containing `$name` or
        `${expr}` yield a list of parts: ("lit", text) and
        ("expr", source, line, col) — the parser turns those into code.
        `$$` is a literal dollar sign.
        """
        self._advance()  # opening quote
        parts: list[tuple] = []
        chars: list[str] = []

        def flush_literal():
            if chars:
                parts.append(("lit", "".join(chars)))
                chars.clear()

        while True:
            ch = self._peek()
            if ch == "\0" or ch == "\n":
                self._error("unterminated string", line, col)
            if ch == '"':
                self._advance()
                break
            if ch == "\\":
                self._advance()
                esc = self._peek()
                if esc == "\0":
                    self._error("unterminated string", line, col)
                if esc not in _ESCAPES:
                    self._error(f"invalid escape '\\{esc}'")
                chars.append(_ESCAPES[esc])
                self._advance()
                continue
            if ch == "$":
                nxt = self._peek(1)
                if nxt == "$":
                    self._advance()
                    self._advance()
                    chars.append("$")
                    continue
                if nxt == "{":
                    flush_literal()
                    expr_line, expr_col = self.line, self.col + 2
                    self._advance()  # $
                    self._advance()  # {
                    parts.append(("expr", self._capture_interpolation(line, col), expr_line, expr_col))
                    continue
                if nxt == "_" or nxt.isalpha():
                    flush_literal()
                    expr_line, expr_col = self.line, self.col + 1
                    self._advance()  # $
                    start = self.pos
                    while self._peek() == "_" or self._peek().isalnum():
                        self._advance()
                    parts.append(("expr", self.source[start : self.pos], expr_line, expr_col))
                    continue
                chars.append("$")
                self._advance()
                continue
            chars.append(ch)
            self._advance()

        flush_literal()
        if any(part[0] == "expr" for part in parts):
            return Token(TokenType.STRING, parts, line, col)
        return Token(TokenType.STRING, "".join(part[1] for part in parts), line, col)

    def _capture_interpolation(self, line: int, col: int) -> str:
        """Capture raw `${...}` source up to the matching close brace."""
        depth = 1
        chars: list[str] = []
        while True:
            ch = self._peek()
            if ch == "\0" or ch == "\n":
                self._error("unterminated string interpolation", line, col)
            if ch == '"':
                # Copy a nested string verbatim (its own interpolation is
                # handled when the snippet is parsed later).
                chars.append(self._advance())
                while True:
                    inner = self._peek()
                    if inner == "\0" or inner == "\n":
                        self._error("unterminated string in interpolation", line, col)
                    chars.append(self._advance())
                    if inner == "\\":
                        if self._peek() not in ("\0", "\n"):
                            chars.append(self._advance())
                    elif inner == '"':
                        break
                continue
            if ch == "{":
                depth += 1
                chars.append(self._advance())
                continue
            if ch == "}":
                depth -= 1
                self._advance()
                if depth == 0:
                    return "".join(chars)
                chars.append("}")
                continue
            chars.append(self._advance())

    def _operator(self, line: int, col: int) -> Token:
        for text, token_type in _MULTI_CHAR_OPS:
            if self.source.startswith(text, self.pos):
                for _ in text:
                    self._advance()
                return Token(token_type, text, line, col)
        ch = self._peek()
        token_type = _SINGLE_CHAR_OPS.get(ch)
        if token_type is None:
            self._error(f"unexpected character {ch!r}")
        self._advance()
        return Token(token_type, ch, line, col)


def tokenize(source: str) -> list[Token]:
    """Convenience wrapper used by the parser and tests."""
    return Lexer(source).tokenize()
