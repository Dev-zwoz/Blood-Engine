"""Command-line interface: `zwoz run`, `zwoz check`, and the REPL."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TextIO

from . import __version__
from . import nodes
from .errors import ZwozError
from .interpreter import (
    ExitSignal,
    Interpreter,
    _BreakSignal,
    _ContinueSignal,
    _ReturnSignal,
    stringify,
)
from .parser import parse

HELP = """\
Zwoz — a small, friendly programming language

Usage:
  zwoz run <file.zw> [-- args...]   run a program (args available via args())
  zwoz <file.zw> [-- args...]       shorthand for `run`
  zwoz check <file.zw>              parse only; report syntax errors
  zwoz test [dir]                   run *_test.zw / test_*.zw files under dir (default: .)
  zwoz init [dir]                   scaffold a new project with a main.zw
  zwoz web <file.zw> [-o dir]       build a standalone 3D web page (Three.js)
  zwoz play [port]                  start the 3D playground server (default port 8000)
  zwoz repl                         interactive interpreter
  zwoz --version                    print the version
  zwoz --help                       show this help

Exit codes: 0 ok · 2 usage · 65 lex/parse error · 66 file not found · 70 runtime error
"""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(HELP, file=sys.stderr)
        return 2

    command, rest = args[0], args[1:]
    if command in ("-h", "--help", "help"):
        print(HELP)
        return 0
    if command in ("-V", "--version", "version"):
        print(f"zwoz {__version__}")
        return 0
    if command == "repl":
        return run_repl()
    if command == "check":
        return _check_command(rest)
    if command == "test":
        return _test_command(rest)
    if command == "init":
        return _init_command(rest)
    if command == "web":
        return _web_command(rest)
    if command == "play":
        return _play_command(rest)
    if command == "run":
        return _run_command(rest)
    if command.endswith(".zw"):
        return _run_command(args)
    print(f"zwoz: unknown command {command!r}\n", file=sys.stderr)
    print(HELP, file=sys.stderr)
    return 2


def _split_script_args(rest: list[str]) -> tuple[list[str], list[str]]:
    """Split `[file, ...]` from script args after `--`."""
    if "--" in rest:
        idx = rest.index("--")
        return rest[:idx], rest[idx + 1 :]
    return rest, []


def _read_source(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        print(f"zwoz: no such file: {path}", file=sys.stderr)
    except UnicodeDecodeError:
        print(f"zwoz: {path} is not valid UTF-8 text", file=sys.stderr)
    except OSError as exc:
        print(f"zwoz: cannot read {path}: {exc}", file=sys.stderr)
    return None


def _test_command(rest: list[str]) -> int:
    """Run every `*_test.zw` / `test_*.zw` file under a directory; exit 0 iff all pass."""
    directory = rest[0] if rest else "."
    root = Path(directory)
    if not root.is_dir():
        print(f"zwoz: not a directory: {directory}", file=sys.stderr)
        return 66
    files = sorted(
        path
        for path in root.rglob("*.zw")
        if path.name.startswith("test_") or path.name.endswith("_test.zw")
    )
    if not files:
        print(f"zwoz: no test files found in {directory}", file=sys.stderr)
        return 66
    failures = 0
    for path in files:
        source = _read_source(str(path))
        if source is None:
            print(f"FAIL {path}: cannot read file", file=sys.stdout)
            failures += 1
            continue
        interpreter = Interpreter(source_dir=path.parent)
        try:
            interpreter.execute(parse(source))
        except ExitSignal as signal:
            if signal.code == 0:
                print(f"PASS {path}")
            else:
                print(f"FAIL {path}: exited with code {signal.code}")
                failures += 1
        except ZwozError as exc:
            print(f"FAIL {exc.format(path)}")
            failures += 1
        except RecursionError:
            print(f"FAIL {path}: ZwozRuntimeError: stack overflow (recursion too deep)")
            failures += 1
        else:
            print(f"PASS {path}")
    print(f"{len(files) - failures}/{len(files)} tests passed")
    return 0 if failures == 0 else 1


_INIT_MAIN = '''// Welcome to Zwoz! Run this file with:  zwoz main.zw
print("hello, world!");

let name = "there";
print("hello, $name!");

fn fib(n: int) -> int {
    if n < 2 { return n; }
    return fib(n - 1) + fib(n - 2);
}
print(fib(10));
'''


def _init_command(rest: list[str]) -> int:
    """Scaffold a new project: `zwoz init [dir]` creates the dir (or cwd) with main.zw."""
    target = Path(rest[0]) if rest else Path(".")
    main_file = target / "main.zw"
    if main_file.exists():
        print(f"zwoz: {main_file} already exists", file=sys.stderr)
        return 2
    try:
        target.mkdir(parents=True, exist_ok=True)
        main_file.write_text(_INIT_MAIN, encoding="utf-8")
    except OSError as exc:
        print(f"zwoz: cannot create project: {exc.strerror or exc}", file=sys.stderr)
        return 66
    print(f"created {main_file}")
    print(f"run it with: zwoz {main_file}")
    return 0


def _webassets_dir() -> Path:
    return Path(__file__).parent / "webassets"


def _web_command(rest: list[str]) -> int:
    """Build a standalone 3D web page: transpile + vendored Three.js/runtime."""
    from .transpiler import transpile_source

    source_file = None
    out_dir = None
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg in ("-o", "--out"):
            if i + 1 >= len(rest):
                print("usage: zwoz web <file.zw> [-o dir]", file=sys.stderr)
                return 2
            out_dir = rest[i + 1]
            i += 2
        elif arg.startswith("-"):
            print(f"zwoz: unknown option {arg!r}", file=sys.stderr)
            print("usage: zwoz web <file.zw> [-o dir]", file=sys.stderr)
            return 2
        elif source_file is None:
            source_file = arg
            i += 1
        else:
            print("usage: zwoz web <file.zw> [-o dir]", file=sys.stderr)
            return 2
    if source_file is None:
        print("usage: zwoz web <file.zw> [-o dir]", file=sys.stderr)
        return 2
    source = _read_source(source_file)
    if source is None:
        return 66
    try:
        js = transpile_source(source)
    except ZwozError as exc:
        print(exc.format(source_file), file=sys.stderr)
        return exc.exit_code
    target = Path(out_dir) if out_dir else Path(source_file).stem + "-web"
    assets = _webassets_dir()
    try:
        target.mkdir(parents=True, exist_ok=True)
        for name in ("three.min.js", "zwoz_runtime.js", "zwoz3d.js"):
            (target / name).write_bytes((assets / name).read_bytes())
        (target / "game.js").write_text(js, encoding="utf-8")
        (target / "index.html").write_text(
            (assets / "page.html").read_text(encoding="utf-8"), encoding="utf-8"
        )
    except OSError as exc:
        print(f"zwoz: cannot write web build: {exc.strerror or exc}", file=sys.stderr)
        return 66
    print(f"built {target}/index.html")
    print("open it in a browser, or serve the folder:  python3 -m http.server --directory "
          f"{target}")
    return 0


def _play_command(rest: list[str]) -> int:
    port = 8000
    if rest:
        if not rest[0].isdigit():
            print("usage: zwoz play [port]", file=sys.stderr)
            return 2
        port = int(rest[0])
    from .server import serve

    try:
        serve(port)
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"zwoz: cannot start playground server: {exc.strerror or exc}", file=sys.stderr)
        return 2
    return 0


def _check_command(rest: list[str]) -> int:
    files, _ = _split_script_args(rest)
    if len(files) != 1:
        print("usage: zwoz check <file.zw>", file=sys.stderr)
        return 2
    path = files[0]
    source = _read_source(path)
    if source is None:
        return 66
    try:
        parse(source)
    except ZwozError as exc:
        print(exc.format(path), file=sys.stderr)
        return exc.exit_code
    print(f"{path}: OK")
    return 0


def _run_command(rest: list[str]) -> int:
    files, script_args = _split_script_args(rest)
    if len(files) != 1:
        print("usage: zwoz run <file.zw> [-- args...]", file=sys.stderr)
        return 2
    path = files[0]
    source = _read_source(path)
    if source is None:
        return 66
    interpreter = Interpreter(script_args=script_args, source_dir=Path(path).parent)
    try:
        interpreter.execute(parse(source))
    except ExitSignal as signal:
        return signal.code
    except ZwozError as exc:
        print(exc.format(path), file=sys.stderr)
        return exc.exit_code
    except RecursionError:
        print(f"{path}: ZwozRuntimeError: stack overflow (recursion too deep)", file=sys.stderr)
        return 70
    return 0


# -- REPL ------------------------------------------------------------------------

def _is_incomplete(source: str) -> bool:
    """True when brackets/strings/comments are still open (ask for more input)."""
    stack: list[str] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    i = 0
    in_string = False
    in_line_comment = False
    in_block_comment = False
    while i < len(source):
        ch = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
        elif in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 1
        elif in_string:
            if ch == "\\":
                i += 1
            elif ch == '"':
                in_string = False
        else:
            if ch == "/" and nxt == "/":
                in_line_comment = True
                i += 1
            elif ch == "/" and nxt == "*":
                in_block_comment = True
                i += 1
            elif ch == '"':
                in_string = True
            elif ch in "([{":
                stack.append(ch)
            elif ch in pairs:
                if not stack or stack[-1] != pairs[ch]:
                    return False  # mismatched: let the parser report it
                stack.pop()
        i += 1
    return bool(stack) or in_string or in_block_comment


def _parse_repl_chunk(chunk: str, err: TextIO):
    """Parse one REPL chunk.

    Returns (program, incomplete). A chunk that only misses its final
    semicolon (`x + 2` typed at the prompt) is retried with one appended;
    a chunk that ends mid-expression (`1 +`) reports incomplete so the
    REPL asks for a continuation line instead of erroring.
    """
    try:
        return parse(chunk), False
    except ZwozError as exc:
        if getattr(exc, "at_eof", False):
            try:
                return parse(chunk.rstrip() + ";\n"), False
            except ZwozError:
                return None, True
        print(exc.format("<repl>"), file=err)
        return None, False


def run_repl(output: TextIO | None = None, error_output: TextIO | None = None, input_fn=input) -> int:
    out: TextIO = output if output is not None else sys.stdout
    err: TextIO = error_output if error_output is not None else sys.stderr
    interpreter = Interpreter(output=out)
    buffer = ""
    while True:
        prompt = "zwoz> " if not buffer else "... "
        try:
            line = input_fn(prompt)
        except EOFError:
            out.write("\n")
            return 0
        except KeyboardInterrupt:
            out.write("\n")
            buffer = ""
            continue
        buffer += line + "\n"
        if _is_incomplete(buffer):
            continue
        chunk, buffer = buffer, ""
        program, incomplete = _parse_repl_chunk(chunk, err)
        if incomplete:
            buffer = chunk  # e.g. "1 +" — ask for the rest
            continue
        if program is None:
            continue
        try:
            for statement in program.statements:
                result = interpreter.execute_statement(statement, interpreter.globals)
                if isinstance(statement, nodes.ExprStmt) and result is not None:
                    print(stringify(result), file=out)
        except ExitSignal as signal:
            return signal.code
        except _ReturnSignal:
            print("<repl>: ZwozRuntimeError: 'return' outside a function", file=err)
        except _BreakSignal:
            print("<repl>: ZwozRuntimeError: 'break' outside a loop", file=err)
        except _ContinueSignal:
            print("<repl>: ZwozRuntimeError: 'continue' outside a loop", file=err)
        except ZwozError as exc:
            print(exc.format("<repl>"), file=err)
        except RecursionError:
            print("<repl>: ZwozRuntimeError: stack overflow (recursion too deep)", file=err)


if __name__ == "__main__":
    raise SystemExit(main())
