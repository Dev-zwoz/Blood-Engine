"""Error types for Zwoz, carrying source positions when known."""

from __future__ import annotations


class ZwozError(Exception):
    """Base class for every error the language reports to the user."""

    exit_code = 70

    def __init__(self, message: str, line: int | None = None, col: int | None = None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col

    def format(self, source_name: str = "<input>") -> str:
        if self.line is not None:
            where = f"{source_name}:{self.line}"
            if self.col is not None:
                where += f":{self.col}"
            return f"{where}: {type(self).__name__}: {self.message}"
        return f"{source_name}: {type(self).__name__}: {self.message}"


class LexError(ZwozError):
    """Raised while turning source text into tokens."""

    exit_code = 65


class ParseError(ZwozError):
    """Raised while building the AST from tokens."""

    exit_code = 65

    def __init__(
        self,
        message: str,
        line: int | None = None,
        col: int | None = None,
        *,
        at_eof: bool = False,
    ):
        super().__init__(message, line, col)
        # True when the parser ran out of input; the REPL uses this to
        # ask for a continuation line instead of reporting an error.
        self.at_eof = at_eof


class ZwozRuntimeError(ZwozError):
    """Raised while a program is running."""

    exit_code = 70
