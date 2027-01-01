# Zwoz grammar (v0.1)

EBNF. Terminals are quoted. `;` terminates simple statements; blocks and
declarations do not need one (a trailing `;` is allowed and ignored).

```ebnf
program     = { statement } EOF ;

statement   = let_stmt
            | fn_decl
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
assign_stmt = ( IDENT | index_expr ) assign_op expression ";" ;
assign_op   = "=" | "+=" | "-=" | "*=" | "/=" | "%=" ;
expr_stmt   = expression ";" ;

if_stmt     = "if" expression block [ "else" ( if_stmt | block ) ] ;
while_stmt  = "while" expression block ;
for_stmt    = "for" IDENT "in" expression block ;
return_stmt = "return" [ expression ] ";" ;
break_stmt  = "break" ";" ;
continue_stmt = "continue" ";" ;
block       = "{" { statement } "}" ;

fn_decl     = "fn" IDENT "(" [ params ] ")" block ;
fn_expr     = "fn" "(" [ params ] ")" block ;          (* anonymous function / closure *)
params      = IDENT { "," IDENT } ;

expression  = or_expr ;
or_expr     = and_expr { "||" and_expr } ;
and_expr    = equality { "&&" equality } ;
equality    = comparison { ("==" | "!=") comparison } ;
comparison  = term { ("<" | "<=" | ">" | ">=") term } ;
term        = factor { ("+" | "-") factor } ;
factor      = unary { ("*" | "/" | "%") unary } ;
unary       = ("!" | "-") unary | power ;
power       = postfix [ "**" unary ] ;                  (* right-associative *)
postfix     = primary { "(" [ args ] ")" | "[" expression "]" } ;
args        = expression { "," expression } [ "," ] ;

primary     = INT | FLOAT | STRING | "true" | "false" | "nil"
            | IDENT
            | "(" expression ")"
            | list_lit
            | dict_lit
            | fn_expr ;

list_lit    = "[" [ expression { "," expression } [ "," ] ] "]" ;
dict_lit    = "{" [ pair { "," pair } [ "," ] ] "}" ;
pair        = expression ":" expression ;

INT         = digit { digit } ;
FLOAT       = digit { digit } "." digit { digit } [ exponent ]
            | digit { digit } exponent ;
exponent    = ("e" | "E") [ "+" | "-" ] digit { digit } ;
STRING      = '"' { string_char | escape } '"' ;
escape      = "\" ( "n" | "t" | "r" | "\\" | '"' | "'" | "0" ) ;
IDENT       = ( alpha | "_" ) { alpha | digit | "_" } ;

comment     = "//" { any_char_except_newline } newline
            | "/*" { any_char } "*/" ;
```

## Notes

- Assignment is a statement, not an expression: `x = 1` cannot be nested.
- Only `false` and `nil` are falsey. `0`, `""`, `[]`, `{}` are all truthy.
- `/` always performs float division; `%` is modulo with Python-style sign
  (the result takes the sign of the divisor). `**` is right-associative and
  binds tighter than unary minus: `-2 ** 2 == -4`, `2 ** 3 ** 2 == 512`.
- Dictionary keys may be any int/float/string/bool/nil value. Iterating a
  dictionary yields its keys in insertion order.
- Function declarations and `let` introduce a name in the current scope;
  blocks create child scopes; closures capture their defining scope chain
  by reference, so they see (and can assign) later mutations.
