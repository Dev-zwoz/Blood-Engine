# Zwoz grammar (v0.3)

EBNF. Terminals are quoted. `;` terminates simple statements; blocks and
declarations do not need one (a trailing `;` is allowed and ignored).

```ebnf
program     = { statement } EOF ;

statement   = let_stmt
            | const_stmt
            | fn_decl
            | class_decl
            | import_stmt
            | try_stmt
            | throw_stmt
            | if_stmt
            | while_stmt
            | for_stmt
            | return_stmt
            | break_stmt
            | continue_stmt
            | block
            | assign_stmt
            | expr_stmt ;

let_stmt    = "let" IDENT "=" expression ";" ;
const_stmt  = "const" IDENT "=" expression ";" ;
assign_stmt = ( IDENT | index_expr | member_expr ) assign_op expression ";" ;
assign_op   = "=" | "+=" | "-=" | "*=" | "/=" | "%=" ;
expr_stmt   = expression ";" ;

import_stmt = "import" STRING [ "as" IDENT ] ";" ;
class_decl  = "class" IDENT [ "extends" postfix_expr ] "{" { fn_decl } "}" ;
try_stmt    = "try" block [ "catch" [ IDENT ] block ] [ "finally" block ] ;
              (* at least one of catch/finally is required *)
throw_stmt  = "throw" expression ";" ;

if_stmt     = "if" expression block [ "else" ( if_stmt | block ) ] ;
while_stmt  = "while" expression block ;
for_stmt    = "for" IDENT "in" expression block ;
return_stmt = "return" [ expression ] ";" ;
break_stmt  = "break" ";" ;
continue_stmt = "continue" ";" ;
block       = "{" { statement } "}" ;

fn_decl     = "fn" IDENT "(" [ params ] ")" [ "->" type_name ] block ;
fn_expr     = "fn" "(" [ params ] ")" [ "->" type_name ] block ;
params      = param { "," param } ;
param       = IDENT [ ":" type_name ] ;
type_name   = IDENT { "." IDENT } ;

expression  = ternary ;
ternary     = or_expr [ "?" expression ":" expression ] ;
or_expr     = and_expr { "||" and_expr } ;
and_expr    = equality { "&&" equality } ;
equality    = comparison { ("==" | "!=") comparison } ;
comparison  = term { ("<" | "<=" | ">" | ">=") term } ;
term        = factor { ("+" | "-") factor } ;
factor      = unary { ("*" | "/" | "%") unary } ;
unary       = ("!" | "-") unary | power ;
power       = postfix [ "**" unary ] ;                  (* right-associative *)
postfix     = primary { "(" [ args ] ")"
                      | "[" expression "]"
                      | "." IDENT } ;
args        = expression { "," expression } [ "," ] ;

primary     = INT | FLOAT | STRING | "true" | "false" | "nil"
            | IDENT
            | "super"
            | "(" expression ")"
            | list_lit
            | dict_lit
            | fn_expr ;

list_lit    = "[" "]"
            | "[" comprehension "]"
            | "[" expression { "," expression } [ "," ] "]" ;
comprehension = expression "for" IDENT "in" expression [ "if" expression ] ;
dict_lit    = "{" [ pair { "," pair } [ "," ] ] "}" ;
pair        = expression ":" expression ;

INT         = digit { digit } ;
FLOAT       = digit { digit } "." digit { digit } [ exponent ]
            | digit { digit } exponent ;
exponent    = ("e" | "E") [ "+" | "-" ] digit { digit } ;
STRING      = '"' { string_char | escape | interpolation } '"' ;
interpolation = "$$"
              | "$" IDENT
              | "${" <balanced-brace source, parsed as expression> "}" ;
escape      = "\" ( "n" | "t" | "r" | "\\" | '"' | "'" | "0" | "$" ) ;
IDENT       = ( alpha | "_" ) { alpha | digit | "_" } ;

comment     = "//" { any_char_except_newline } newline
            | "/*" { any_char } "*/" ;
```

## Notes

- Assignment is a statement, not an expression: `x = 1` cannot be nested.
  Targets may be variables, indexes (`xs[0] = v`), or members (`obj.f = v`,
  which also works on dicts and modules).
- Only `false` and `nil` are falsey. `0`, `""`, `[]`, `{}` are all truthy.
- `/` always performs float division; `%` is modulo with Python-style sign
  (the result takes the sign of the divisor). `**` is right-associative and
  binds tighter than unary minus: `-2 ** 2 == -4`, `2 ** 3 ** 2 == 512`.
- Dictionary keys may be any int/float/string/bool/nil value. Iterating a
  dictionary yields its keys in insertion order.
- Function declarations and `let` introduce a name in the current scope;
  blocks create child scopes; closures capture their defining scope chain
  by reference, so they see (and can assign) later mutations.
- `const` names cannot be reassigned (at runtime) in the scope where they
  are declared; `let` in a nested scope may shadow them.
- Type annotations (`fn f(a: int) -> string`) are optional and checked at
  runtime at call/return boundaries. Names: `int`, `float` (any number),
  `string`, `bool`, `list`, `dict`, `function`, `nil`, `any`, or a class
  name (optionally dotted, e.g. `mymod.Point`).
- Classes: methods are `fn` declarations in the body; `self` is bound
  inside methods (an ordinary variable the user may also reassign).
  `super` evaluates to the superclass view and is only valid inside
  methods of a class with a superclass. Calling a class constructs an
  instance, running its `init` method if one exists. If the class defines
  `fn str()`, `print`/`str`/interpolation use it.
- Member access `obj.name`: fields of instances, keys of dicts, module
  attributes, class methods, and methods of strings/lists (see README).
- `throw expr;` raises any value. `catch name { ... }` binds `name` to the
  thrown value, or — for runtime errors — to a dict
  `{"message": ..., "type": ..., "line": ..., "col": ...}`.
  `finally` always runs (including on `return`/`break`/`continue`).
  A `throw` with no matching catch becomes a runtime error.
- `import "path" as name;` loads a `.zw` file relative to the importing
  file (default alias = file stem, sanitized). Bare names `math`, `json`,
  `time`, `random`, `fs` load builtin stdlib modules. Modules run once and
  are cached; their top-level definitions become module attributes.
- String interpolation: `"$x"`, `"${expr}"`, `"$$"` for a literal dollar.
  Interpolated values are formatted like `print` (honoring `str()`).

## Web build (same grammar)

`src/zwoz/transpiler.py` compiles this grammar to JavaScript for the browser
(Three.js `game3d` module for 3D games; see README). Runtime differences from
the interpreter: no file imports or `fs`; annotations not enforced; a single
JS number type (so `4 / 2` prints `2`, and `type(2.0)` is `"int"`);
`return`/`break`/`continue` outside a function/loop is a compile-time error.
Everything else — truthiness, equality, interpolation, classes, exceptions —
matches the interpreter, pinned by `tests/test_transpiler.py`.
