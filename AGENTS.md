Zwoz is a small programming language being built in this repo. The reference
implementation is a tree-walking interpreter in pure Python (stdlib only,
Python >= 3.9, no dependencies): `src/zwoz/lexer.py` -> `parser.py` (AST in
`nodes.py`) -> `interpreter.py`, driven by `cli.py` (`run` / `check` / `repl`).

Commands:
- `PYTHONPATH=src python3 -m unittest discover -s tests -v` — full test suite.
- `PYTHONPATH=src python3 -m zwoz run examples/hello.zw` — run a program.
- `PYTHONPATH=src python3 -m zwoz repl` — interactive interpreter.

Rules of the road:
- Keep the interpreter dependency-free and 3.9-compatible.
- Every syntax or semantics change needs tests (lexer/parser/interpreter/cli
  suites in `tests/`) and a matching update to `docs/grammar.md`.
- Only `false` and `nil` are falsey; `/` is float division; `**` is
  right-associative. Pinned by tests — change docs+tests together if altered.
