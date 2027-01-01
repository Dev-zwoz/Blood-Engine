"""AST node definitions for Zwoz.

Every node records the line/column where it started so runtime errors
can point at the offending statement or expression.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Node:
    line: int = 1
    col: int = 1


# -- statements -------------------------------------------------------------

@dataclass
class Program(Node):
    statements: list = field(default_factory=list)


@dataclass
class Block(Node):
    statements: list = field(default_factory=list)


@dataclass
class Let(Node):
    name: str = ""
    value: object = None  # expression node


@dataclass
class Assign(Node):
    target: object = None  # Variable or Index node
    op: str = "="  # "=", "+=", "-=", "*=", "/=", "%="
    value: object = None  # expression node


@dataclass
class ExprStmt(Node):
    expr: object = None


@dataclass
class If(Node):
    condition: object = None
    then_branch: object = None  # Block
    else_branch: object = None  # Block | If | None


@dataclass
class While(Node):
    condition: object = None
    body: object = None  # Block


@dataclass
class For(Node):
    var: str = ""
    iterable: object = None
    body: object = None  # Block


@dataclass
class FnDecl(Node):
    name: str = ""
    params: list = field(default_factory=list)
    body: object = None  # Block
    param_types: list = field(default_factory=list)  # list[str | None], parallel to params
    return_type: str | None = None


@dataclass
class Return(Node):
    value: object = None  # expression node or None


@dataclass
class Break(Node):
    pass


@dataclass
class Continue(Node):
    pass


@dataclass
class ConstDecl(Node):
    name: str = ""
    value: object = None  # expression node


@dataclass
class Import(Node):
    path: str = ""  # literal module path / builtin module name
    alias: str = ""  # bound name (parser fills the default from the path)


@dataclass
class Try(Node):
    body: object = None  # Block
    catch_name: str | None = None
    catch_body: object = None  # Block | None
    finally_body: object = None  # Block | None


@dataclass
class Throw(Node):
    value: object = None  # expression node


@dataclass
class ClassDecl(Node):
    name: str = ""
    superclass: object = None  # expression node (e.g. Variable/Member) or None
    methods: list = field(default_factory=list)  # list[FnDecl]


# -- expressions --------------------------------------------------------------

@dataclass
class Literal(Node):
    value: object = None  # int | float | str | bool | None


@dataclass
class Variable(Node):
    name: str = ""


@dataclass
class Binary(Node):
    op: str = ""  # + - * / % ** == != < <= > >=
    left: object = None
    right: object = None


@dataclass
class Logical(Node):
    op: str = ""  # && or ||
    left: object = None
    right: object = None


@dataclass
class Unary(Node):
    op: str = ""  # ! or -
    operand: object = None


@dataclass
class Call(Node):
    callee: object = None
    args: list = field(default_factory=list)


@dataclass
class Index(Node):
    obj: object = None
    index: object = None


@dataclass
class ListLit(Node):
    items: list = field(default_factory=list)


@dataclass
class DictLit(Node):
    pairs: list = field(default_factory=list)  # list of (key_expr, value_expr)


@dataclass
class FuncExpr(Node):
    params: list = field(default_factory=list)
    body: object = None  # Block
    param_types: list = field(default_factory=list)  # list[str | None], parallel to params
    return_type: str | None = None


@dataclass
class Member(Node):
    obj: object = None
    name: str = ""


@dataclass
class Super(Node):
    pass


@dataclass
class Ternary(Node):
    condition: object = None
    then_expr: object = None
    else_expr: object = None


@dataclass
class StringInterp(Node):
    parts: list = field(default_factory=list)  # Literal nodes and expression nodes


@dataclass
class ListComp(Node):
    expr: object = None
    var: str = ""
    iterable: object = None
    condition: object = None  # expression node or None
