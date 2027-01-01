# Zwoz

**A small, friendly programming language — designed, built and tested from scratch in this repo.**

Zwoz has everything a modern little language needs: variables, functions with closures,
lists and dictionaries, loops, recursion, string handling, and a REPL — with clean errors
that point at the offending line. The reference implementation is a tree-walking interpreter
in pure Python (standard library only), so it runs anywhere Python 3.9+ runs.

```zwoz
// hello.zw
fn greet(name) {
  return "hello, " + name + "!";
}

for who in ["world", "Balikpapan", "every programmer"] {
  print(greet(who));
}
```

## Quick start

No dependencies — Python 3.9+ is all you need:

```sh
# run straight from the repo checkout:
PYTHONPATH=src python3 -m zwoz run examples/hello.zw
PYTHONPATH=src python3 -m zwoz repl

# or install the `zwoz` command:
pip install .
zwoz run examples/fib.zw
zwoz repl
```

## Language tour

### Values and variables

```zwoz
let age = 27;              // int
let pi = 3.14159;          // float
let name = "Ada";          // string (escapes: \n \t \\ \" \0)
let admin = false;         // bool
let nothing = nil;         // nil — the "no value" value

let xs = [1, 2, 3];        // list
let user = {"name": "Ada", "age": 27};   // dict

age += 1;                  // assignment and compound ops: += -= *= /= %=
xs[0] = 99;                // index assignment (negative indexes count from the end)
user["admin"] = true;
```

### Operators

Arithmetic `+ - * / % **` (power is right-associative: `2 ** 3 ** 2 == 512`),
comparison `== != < <= > >=`, logic `&& || !` (short-circuiting). `/` is always
float division (`7 / 2 == 3.5`). Strings concatenate with `+` and repeat with `*`;
lists concatenate with `+` too. Only `false` and `nil` are falsey — `0` and `""` are truthy.

### Functions and closures

```zwoz
fn fib(n) {
  if n < 2 { return n; }          // early return
  return fib(n - 1) + fib(n - 2); // recursion just works
}

fn make_counter(start) {
  let n = start;
  return fn() { n += 1; return n; };   // closure captures n by reference
}

let counter = make_counter(10);
print(counter(), counter());           // 11 12
```

Bare `return;` (or falling off the end) yields `nil`. Functions are values:
pass them, return them, store them in lists.

### Control flow

```zwoz
if score >= 90 {
  print("A");
} else if score >= 80 {
  print("B");
} else {
  print("keep going");
}

let i = 0;
while i < 3 {
  i += 1;
}

for item in cart {          // lists, strings (chars), dicts (keys), range(...)
  print(item);
}

for j in range(1, 4) {      // 1, 2, 3
  if j == 2 { continue; }
  print(j);
}
```

Blocks `{ ... }` create scopes; `let` inside a block shadows outer names.

### Builtins

`print(...)`, `write(...)` (no newline), `len(x)`, `push(list, v)`, `pop(list)`,
`type(x)`, `str(x)`, `int(x)`, `float(x)`, `input("prompt")`, `range(...)`,
`abs(x)`, `min(...)`, `max(...)` (values or a single list), `args()` (script
arguments after `--`), and `exit(code)`.

## CLI

```text
zwoz run <file.zw> [-- args...]   run a program
zwoz <file.zw> [-- args...]       shorthand for run
zwoz check <file.zw>              parse only
zwoz repl                         interactive interpreter (multiline aware)
zwoz --version / --help
```

Exit codes: `0` ok · `2` usage · `65` lex/parse error · `66` file not found ·
`70` runtime error (or whatever `exit(code)` requested). Errors look like:

```text
game.zw:4:10: ZwozRuntimeError: undefined variable 'score'
```

## Examples

| File | Shows |
| --- | --- |
| [`examples/hello.zw`](examples/hello.zw) | variables, lists, `for` |
| [`examples/fib.zw`](examples/fib.zw) | recursion + `while` |
| [`examples/fizzbuzz.zw`](examples/fizzbuzz.zw) | `range`, `%`, else-if chains |
| [`examples/lists.zw`](examples/lists.zw) | dicts, counting, `push`/`pop`, `len`/`max` |
| [`examples/closures.zw`](examples/closures.zw) | closures capturing mutable state |

## How it works

```text
source .zw ──▶ lexer ──▶ tokens ──▶ parser ──▶ AST ──▶ interpreter ──▶ output
              (lexer.py)            (parser.py)        (interpreter.py)
```

- **`src/zwoz/lexer.py`** — tokenizer with positions, comments, string escapes.
- **`src/zwoz/parser.py`** — recursive-descent parser encoding the precedence table.
- **`src/zwoz/nodes.py`** — AST node definitions (every node carries line:col).
- **`src/zwoz/interpreter.py`** — tree-walking evaluator: lexical environments,
  closures, builtins, and type-aware equality (`1 == true` is `false`).
- **`src/zwoz/cli.py`** — `run`/`check` commands and the multiline-aware REPL.
- Full grammar: [`docs/grammar.md`](docs/grammar.md).

## Development

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v   # 61 tests
PYTHONPATH=src python3 -m zwoz run examples/hello.zw
```

Lexer, parser, interpreter and CLI are each covered by their own test module
in `tests/`. When you change the syntax, update `docs/grammar.md` too.

## Roadmap

- [ ] String interpolation (`"hi $name"`) and more string methods
- [ ] Modules: `import "file.zw"` with namespacing
- [ ] Bytecode compiler + VM (replace/augment the tree-walker, keep the front end)
- [ ] A browser playground (compile Zwoz → JavaScript, or port the interpreter)
- [ ] Self-hosting: write the interpreter in Zwoz itself
- [ ] Package manager (`zwoz.toml`, like Cargo's manifest)

## License

MIT — see [LICENSE](LICENSE).

---

*History note: this repo previously held "Blood Engine", a game-engine experiment
in the Blood language. The project pivoted to building a language of our own;
the engine work remains in git history (commit `f88e622`).*
