# Zwoz

**A friendly, full-featured programming language — designed, built and tested from scratch in this repo.**

Zwoz v0.2 is a proper little language: variables and constants, functions with
closures, classes with inheritance, exceptions, modules and a standard library,
string interpolation, type annotations, list comprehensions, and a REPL — with
clean errors that point at the offending line. The reference implementation is a
tree-walking interpreter in pure Python (standard library only), so it runs
anywhere Python 3.9+ runs. The same programs can also be **transpiled to
JavaScript for the browser**, including a Three.js-backed `game3d` module
for building 3D games in Zwoz (see [Zwoz 3D](#zwoz-3d-games-in-the-browser)).

```zwoz
// everything at once:
import "math" as math;

class Vector {
    fn init(x: float, y: float) { self.x = x; self.y = y; }
    fn len() -> float { return math.sqrt(self.x ** 2 + self.y ** 2); }
    fn str() { return "(${self.x}, ${self.y})"; }
}

const ORIGIN = Vector(0, 0);
let vs = [Vector(3, 4), Vector(1, 1)];
for v in vs { print("$v has length ${v.len()}"); }
print([v.len() for v in vs if v.len() > 2]);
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
zwoz init myapp && zwoz run myapp/main.zw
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

const LIMIT = 100;         // constants: reassigning one is a runtime error

age += 1;                  // assignment and compound ops: += -= *= /= %=
xs[0] = 99;                // index assignment (negative indexes count from the end)
user["admin"] = true;
```

### Operators

Arithmetic `+ - * / % **` (power is right-associative: `2 ** 3 ** 2 == 512`),
comparison `== != < <= > >=`, logic `&& || !` (short-circuiting), and the
ternary conditional `cond ? a : b`. `/` is always float division
(`7 / 2 == 3.5`). Strings concatenate with `+` and repeat with `*`; lists
concatenate with `+` too. Only `false` and `nil` are falsey — `0` and `""` are truthy.

### Strings: interpolation and methods

```zwoz
let who = "world";
print("hello, $who!");                 // hello, world!
print("1 + 2 = ${1 + 2}");             // 1 + 2 = 3
print("cost: $$5");                    // cost: $5

print(" Hello ".trim().upper());       // HELLO
print("a,b,c".split(","));             // ["a", "b", "c"]
print(",".join(["x", "y"]));           // x,y
print("hello".replace("l", "L"));      // heLLo
print("hello".starts_with("he"));      // true
```

String methods: `upper lower trim strip title capitalize reverse split(sep)
join(list) replace(a, b) starts_with ends_with contains find`.

### Functions, closures, and optional type annotations

```zwoz
fn fib(n: int) -> int {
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
pass them, return them, store them in lists. Annotations
(`fn f(a: int) -> string`) are optional and checked at runtime at call
boundaries — types: `int`, `float`, `string`, `bool`, `list`, `dict`,
`function`, `nil`, `any`, or a class name.

### Classes and inheritance

```zwoz
class Animal {
  fn init(name) { self.name = name; }
  fn speak() { return "..."; }
  fn describe() { return "${self.name} says ${self.speak()}"; }
  fn str() { return self.describe(); }    // print() uses this
}

class Dog extends Animal {
  fn speak() { return "woof " + super.speak(); }
}

let rex = Dog("Rex");
print(rex);            // Rex says woof ...
rex.name = "Max";      // fields are just attributes
print(rex.name);
```

Calling a class constructs an instance (`init` runs if defined). Inside a
method, `self` is the instance and `super.name` reaches the parent class's
member. Methods can be stored and called later (`let g = rex.speak; g();`).

Explore the full version: [`examples/oop.zw`](examples/oop.zw).

### Lists, dicts, and comprehensions

```zwoz
let xs = [1, 2, 3, 4];
print(xs.map(fn(x) { return x * x; }));        // [1, 4, 9, 16]
print(xs.filter(fn(x) { return x % 2 == 0; })); // [2, 4]
print(xs.reduce(fn(a, b) { return a + b; }));   // 10

print([x * 2 for x in xs if x > 2]);            // [6, 8]  (comprehension)

let d = {"a": 1};
d.b = 2;                     // member syntax works on dicts too
print(keys(d), values(d));   // ["a", "b"] [1, 2]
print(d.a);                  // 1
```

List methods: `append/push pop map filter reduce contains/includes index
join reverse sort`. (`sort`/`reverse` return new lists; `append`/`push` mutate.)

### Control flow and exceptions

```zwoz
if score >= 90 {
  print("A");
} else if score >= 80 {
  print("B");
} else {
  print("keep going");
}

while n > 0 { n -= 1; }
for item in cart { print(item); }        // lists, strings, dicts, range(...)
for j in range(1, 4) { if j == 2 { continue; } print(j); }

try {
  throw {"code": 404};
} catch e {
  print("failed with code ${e.code}");   // throw carries any value
} finally {
  print("always runs");                  // even on return/break/continue
}

// Runtime errors are catchable — e is {"message", "type", "line", "col"}.
try { let xs = [1]; print(xs[9]); } catch e { print(e.message); }
```

Blocks `{ ... }` create scopes; `let` inside a block shadows outer names.

### Modules and the standard library

```zwoz
import "./lib.zw" as lib;     // your own files (relative to the importer)
import "math" as math;        // builtin stdlib modules
import "json" as json;
import "random" as r;
import "time" as t;
import "fs" as fs;

print(lib.greet("zwoz"));                 // hello, zwoz!
print(math.sqrt(144));                    // 12.0
print(json.loads("{\"a\": 1}").a);        // 1
r.seed(42);
print(r.randint(1, 6));                   // deterministic after seeding
fs.write("out.txt", "hi");
print(fs.read("out.txt"));                // hi
```

Modules run once and are cached; `import "./sub/mid.zw";` without `as`
binds the file stem (`mid`). See [`examples/modules.zw`](examples/modules.zw).

- **`math`** — `sqrt pow abs floor ceil round sin cos tan asin acos atan atan2
  log log10 exp hypot gcd`, constants `pi e tau inf`.
- **`json`** — `loads(text)`, `dumps(value)`.
- **`time`** — `now()` (seconds since epoch), `sleep(seconds)`.
- **`random`** — `random() randint(a, b) randrange(...) choice(seq)
  shuffle(list) seed(x)`.
- **`fs`** — `read write append exists is_dir is_file list_dir mkdir remove`
  (paths are relative to the importing file).

### Zwoz 3D: games in the browser

Zwoz transpiles to JavaScript, and the `game3d` builtin module is backed by
[Three.js](https://threejs.org/). Write a 3D game in Zwoz, run it in the
playground while you edit, or build a standalone web page:

```zwoz
import "game3d" as g;

g.setup({"background": [16, 18, 36]});
g.camera(0, 11, 13);
g.ground(30, [36, 42, 64]);

let hero = g.cube(1, [255, 122, 80]);
hero.position = [0, 0.5, 5];

g.on_tick(fn(dt, t) {
    if g.key_down("right") { hero.move([dt * 6, 0, 0]); }
    hero.rotate([0, dt, 0]);
});

g.run();
```

```sh
zwoz play                                  # playground: editor + live 3D view
zwoz web examples_web/gem_collector.zw     # standalone page (open or host it)
```

- **Scene**: `g.setup(options?)`, `g.camera(x, y, z)`, `g.look_at([x, y, z])`
- **Objects**: `g.cube(size, color)`, `g.sphere(r, color)`, `g.plane(w, h, color)`,
  `g.ground(size, color)`, `g.cylinder(rTop, rBottom, h, color)`, `g.cone(r, h, color)`,
  `g.torus(radius, tube, color)`, `g.capsule(radius, length, color)` (great for limbs) —
  created objects join the scene automatically;
  `g.add(obj)` / `g.remove(obj)` manage them
- **Custom meshes**: `g.mesh(vertices, faces, color)` builds a mesh from your own
  `[x, y, z]` vertex lists and face index lists; `obj.wireframe = true` renders wireframe
- **Rigging**: `g.bone("hips")`, `g.bone("head", torso)` build a bone hierarchy;
  `g.rig(root)` collects it (`rig.bone("head")`, `rig.bone_names()`);
  `some_bone.attach(mesh)` parents a mesh to a bone so it follows your posing;
  `g.skin(rig, verts, faces, weights, color)` (per-vertex `[bone, weight]` pairs) and
  `g.skin_auto(rig, verts, faces, color)` (automatic nearest-bone weights) create
  truly skinned meshes — rotate bones in your tick function to animate
- **Colors**: `[r, g, b]` (0–255), a hex int, or a string like `"#ff8800"`
- **Transforms**: `obj.position`, `obj.rotation`, `obj.scale`, `obj.color` properties;
  `obj.move([x, y, z])`, `obj.rotate([x, y, z])`, `obj.look_at([x, y, z])`
- **Lights**: `g.light(x, y, z, color, intensity?)`, `g.ambient(color, intensity?)`
  (setup already adds a basic ambient + directional light)
- **Loop & input**: `g.on_tick(fn(dt, t) { ... })`, `g.run()`, `g.stop()`,
  `g.key_down("left")` / `"a"` / `"space"` …, `g.keys()`, `g.mouse()`

A complete little game — move a hero cube, collect bobbing gems — lives in
[`examples_web/gem_collector.zw`](examples_web/gem_collector.zw).

Web-build notes: it's the same language, with a few platform differences —
`import` of your own `.zw` files and the `fs` module aren't available (builtin
modules are), type annotations aren't enforced, and JS has a single number
type so `4 / 2` prints as `2` rather than `2.0`.

### Builtins

`print(...)`, `write(...)` (no newline), `len(x)`, `push(list, v)`, `pop(list)`,
`type(x)`, `str(x)`, `int(x)`, `float(x)`, `input("prompt")`, `range(...)`,
`abs(x)`, `min(...)`, `max(...)` (values or a single list), `keys(d)`,
`values(d)`, `items(d)`, `assert(cond, "message")`, `args()` (script
arguments after `--`), and `exit(code)`.

## CLI

```text
zwoz run <file.zw> [-- args...]   run a program
zwoz <file.zw> [-- args...]       shorthand for run
zwoz check <file.zw>              parse only
zwoz test [dir]                   run *_test.zw / test_*.zw under dir
zwoz init [dir]                   scaffold a new project (main.zw)
zwoz web <file.zw> [-o dir]       build a standalone 3D web page (Three.js)
zwoz play [port]                  3D playground server in your browser
zwoz repl                         interactive interpreter (multiline aware)
zwoz --version / --help
```

Exit codes: `0` ok · `2` usage · `65` lex/parse error · `66` file not found ·
`70` runtime error (or whatever `exit(code)` requested). Errors look like:

```text
game.zw:4:10: ZwozRuntimeError: undefined variable 'score'
```

Write tests in Zwoz itself — any `*_test.zw` file that finishes without an
error passes:

```zwoz
import "math" as m;
assert(m.sqrt(25) == 5, "sqrt is broken");
```

## Examples

| File | Shows |
| --- | --- |
| [`examples/hello.zw`](examples/hello.zw) | variables, lists, `for` |
| [`examples/fib.zw`](examples/fib.zw) | recursion + `while` |
| [`examples/fizzbuzz.zw`](examples/fizzbuzz.zw) | `range`, `%`, else-if chains |
| [`examples/lists.zw`](examples/lists.zw) | dicts, counting, `push`/`pop`, `len`/`max` |
| [`examples/closures.zw`](examples/closures.zw) | closures capturing mutable state |
| [`examples/oop.zw`](examples/oop.zw) | classes, inheritance, `super`, `str()` |
| [`examples/exceptions.zw`](examples/exceptions.zw) | `throw` / `catch` / `finally` |
| [`examples/modules.zw`](examples/modules.zw) (+ `lib.zw`) | imports + stdlib |
| [`examples_web/gem_collector.zw`](examples_web/gem_collector.zw) | a 3D game (web build: `zwoz play` / `zwoz web`) |
| [`examples_web/rigged_hero.zw`](examples_web/rigged_hero.zw) | character rigging: bones, attached body parts, skinned caterpillar |
| [`examples_web/human_model.zw`](examples_web/human_model.zw) | a proper human: `make_human()` with face/hair/capsule limbs, three animated characters |

## How it works

```text
source .zw ──▶ lexer ──▶ tokens ──▶ parser ──▶ AST ──▶ interpreter ──▶ output
              (lexer.py)            (parser.py)        (interpreter.py)
```

- **`src/zwoz/lexer.py`** — tokenizer with positions, comments, string escapes
  and interpolation parts.
- **`src/zwoz/parser.py`** — recursive-descent parser encoding the precedence table.
- **`src/zwoz/nodes.py`** — AST node definitions (every node carries line:col).
- **`src/zwoz/interpreter.py`** — tree-walking evaluator: lexical environments,
  closures, classes, exceptions, modules, builtins, type-aware equality
  (`1 == true` is `false`).
- **`src/zwoz/stdlib.py`** — builtin modules: `math`, `json`, `time`, `random`, `fs`.
- **`src/zwoz/transpiler.py`** — Zwoz → JavaScript transpiler for the web build.
- **`src/zwoz/webassets/`** — the JS runtime (`zwoz_runtime.js`), the Three.js-backed
  `game3d` module (`zwoz3d.js`), vendored Three.js, and the page templates.
- **`src/zwoz/server.py`** — the `zwoz play` playground server (`/compile` endpoint).
- **`src/zwoz/cli.py`** — `run`/`check`/`test`/`init`/`web`/`play` commands and the REPL.
- Full grammar: [`docs/grammar.md`](docs/grammar.md).

## Development

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v   # 130 tests
PYTHONPATH=src python3 -m zwoz run examples/hello.zw
```

Lexer, parser, interpreter, features, CLI and the transpiler/web build are
each covered by their own test module in `tests/` (JS semantics run under Node
when it's available). When you change the syntax, update `docs/grammar.md` too.

## Roadmap

- [ ] Bytecode compiler + VM (replace/augment the tree-walker, keep the front end)
- [x] Browser playground + Three.js 3D games (`zwoz play`, `zwoz web`)
- [ ] Package manager (`zwoz.toml`, like Cargo's manifest)
- [ ] Self-hosting: write the interpreter in Zwoz itself

## License

MIT — see [LICENSE](LICENSE).

---

*History note: this repo previously held "Blood Engine", a game-engine experiment
in the Blood language. The project pivoted to building a language of our own;
the engine work remains in git history (commit `f88e622`).*
