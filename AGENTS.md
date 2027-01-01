Zwoz is a programming language being built in this repo (currently v0.5.1). The
reference implementation is a tree-walking interpreter in pure Python (stdlib
only, Python >= 3.9, no dependencies): `src/zwoz/lexer.py` -> `parser.py`
(AST in `nodes.py`) -> `interpreter.py`, driven by `cli.py` (`run` / `check` /
`test` / `init` / `web` / `play` / `repl`). Builtin stdlib modules live in
`src/zwoz/stdlib.py` (`math`, `json`, `time`, `random`, `fs`). The same
language also transpiles to JavaScript (`src/zwoz/transpiler.py` + JS runtime
in `src/zwoz/webassets/`, incl. the Three.js-backed `game3d` module) for the
browser build served by `src/zwoz/server.py` (`zwoz play`/`web`).

Language surface (v0.2): let/const, functions + closures, classes with
single inheritance (`extends`, `super`, `self`), try/catch/finally + throw,
import (files + stdlib), string interpolation (`$x`, `${expr}`, `$$`),
string/list methods, ternary `?:`, list comprehensions, optional runtime
type annotations (`fn f(a: int) -> bool`), `assert`, dict member syntax.

Commands:
- `PYTHONPATH=src python3 -m unittest discover -s tests -v` — full test suite.
- `PYTHONPATH=src python3 -m zwoz run examples/hello.zw` — run a program.
- `PYTHONPATH=src python3 -m zwoz repl` — interactive interpreter.
- `PYTHONPATH=src python3 -m zwoz test examples` — run `*_test.zw` files.
- `PYTHONPATH=src python3 -m zwoz play 8000` — 3D playground server.
- `PYTHONPATH=src python3 -m zwoz web examples_web/gem_collector.zw` — static 3D page build.

Rules of the road:
- Keep the interpreter dependency-free and 3.9-compatible.
- Every syntax or semantics change needs tests (lexer/parser/interpreter/
  features/cli/transpiler suites in `tests/`) and a matching update to `docs/grammar.md`.
- Only `false` and `nil` are falsey; `/` is float division; `**` is
  right-associative. Pinned by tests — change docs+tests together if altered.
