"""Zwoz -> JavaScript transpiler (the web / 3D build target).

Translates a Zwoz AST into JavaScript that runs on `zwoz_runtime.js`.
Semantics that differ between the languages (truthiness, equality, modulo,
member access, calls, dicts, ...) are delegated to runtime helpers; this
module stays mostly syntactic. Known web-build divergences:

- Integer vs float is not distinguished (JS has one number type), so
  `4 / 2` prints as `2` instead of `2.0`, and `type(2.0)` is "int".
- Type annotations are ignored (no runtime checks in JS output).
- Non-builtin `import "file.zw"` is unsupported; `fs` is unavailable.
- `return`/`break`/`continue` outside a function/loop is a compile-time
  error here instead of a runtime error.
"""

from __future__ import annotations

import json
import math

from . import nodes
from .errors import ZwozError
from .parser import parse

__all__ = ["TranspileError", "transpile", "transpile_source"]


class TranspileError(ZwozError):
    """Raised when a program cannot be transpiled to JavaScript."""

    exit_code = 65


_JS_RESERVED = {
    "break", "case", "catch", "class", "const", "continue", "debugger",
    "default", "delete", "do", "else", "export", "extends", "false",
    "finally", "for", "function", "if", "import", "in", "instanceof",
    "new", "null", "return", "super", "switch", "this", "throw", "true",
    "try", "typeof", "var", "void", "while", "with", "yield", "let",
    "static", "enum", "await", "implements", "package", "protected",
    "interface", "private", "public", "abstract", "boolean", "byte",
    "char", "double", "final", "float", "goto", "int", "long", "native",
    "short", "synchronized", "transient", "volatile", "arguments",
    "eval", "undefined", "NaN", "Infinity",
}

_BUILTINS = {
    "print", "write", "len", "push", "pop", "type", "str", "int", "float",
    "input", "range", "abs", "min", "max", "keys", "values", "items",
    "assert", "args", "exit",
}

_WEB_MODULES = {"math", "json", "time", "random", "game3d", "fs"}


def _js_name(name: str) -> str:
    """Map a Zwoz identifier to a safe JS identifier (variables only)."""
    if name.startswith("__z"):
        return "_" + name
    if name in _JS_RESERVED:
        return name + "_"
    return name


def _js_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _js_literal(value, node) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return repr(value)
    if isinstance(value, str):
        return _js_string(value)
    raise TranspileError(f"unsupported literal {value!r}", node.line, node.col)


def _prescan(statements) -> tuple[set, set]:
    """Names (and const names) declared directly in a statement list."""
    declared: set[str] = set()
    consts: set[str] = set()
    for stmt in statements or []:
        if isinstance(stmt, nodes.Let):
            declared.add(stmt.name)
        elif isinstance(stmt, nodes.ConstDecl):
            declared.add(stmt.name)
            consts.add(stmt.name)
        elif isinstance(stmt, nodes.FnDecl):
            declared.add(stmt.name)
        elif isinstance(stmt, nodes.ClassDecl):
            declared.add(stmt.name)
        elif isinstance(stmt, nodes.Import):
            declared.add(stmt.alias)
    return declared, consts


def _contains_super_init_call(statements) -> bool:
    """True if any statement (not crossing fn/class boundaries) calls super.init."""
    stack = list(statements or [])
    while stack:
        item = stack.pop()
        if isinstance(item, nodes.Call) and isinstance(item.callee, nodes.Member) \
                and isinstance(item.callee.obj, nodes.Super) and item.callee.name == "init":
            return True
        if isinstance(item, (nodes.FuncExpr, nodes.FnDecl, nodes.ClassDecl)):
            continue
        for child in _child_nodes(item):
            stack.append(child)
    return False


def _child_nodes(node):
    if node is None or not hasattr(node, "__dict__"):
        return
    for value in vars(node).values():
        if isinstance(value, nodes.Node):
            yield value
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, nodes.Node):
                    yield item
                elif isinstance(item, tuple):
                    for sub in item:
                        if isinstance(sub, nodes.Node):
                            yield sub


class _Transpiler:
    def __init__(self):
        self.lines: list[str] = []
        self.indent = 0
        self.frames: list[dict] = []  # {declared:set, consts:set, method:bool}
        self.class_stack: list[dict] = []  # {has_super:bool, discard_super_init:bool}
        self.func_depth = 0
        self.loop_depth = 0
        self.temp_counter = 0

    # -- utilities -------------------------------------------------------------
    def _emit(self, text: str) -> None:
        self.lines.append("    " * self.indent + text)

    def _temp(self) -> str:
        self.temp_counter += 1
        return f"__zt{self.temp_counter}"

    def _pos(self, node) -> str:
        return f"{node.line}, {node.col}"

    def _push_frame(self, statements, extra_declared=(), method=False):
        declared, consts = _prescan(statements)
        declared.update(extra_declared)
        self.frames.append({"declared": declared, "consts": consts, "method": method})

    def _pop_frame(self):
        self.frames.pop()

    def _resolve(self, name: str):
        """Return ('var'|'const'|'builtin'|None) for a name, innermost frame wins."""
        for frame in reversed(self.frames):
            if name in frame["declared"]:
                return "const" if name in frame["consts"] else "var"
        if name in _BUILTINS:
            return "builtin"
        return None

    def _error_expr(self, message: str, node) -> str:
        return f"__zerr({_js_string(message)}, {self._pos(node)})"

    # -- program ---------------------------------------------------------------
    def transpile_program(self, program: nodes.Program) -> str:
        self._push_frame(program.statements)
        body: list[str] = []
        saved = self.lines
        self.lines = body
        for stmt in program.statements:
            self._stmt(stmt)
        self.lines = saved
        self._pop_frame()
        out = ['"use strict";', "function __zwoz_main() {"]
        out.extend("    " + line if line else line for line in body)
        out.append("}")
        out.append("__zrunmain(__zwoz_main);")
        return "\n".join(out) + "\n"

    # -- statements ------------------------------------------------------------
    def _stmt(self, stmt) -> None:
        handler = getattr(self, f"_stmt_{type(stmt).__name__}", None)
        if handler is None:
            raise TranspileError(
                f"unsupported statement {type(stmt).__name__} in web build",
                stmt.line, stmt.col,
            )
        handler(stmt)

    def _block_body(self, block: nodes.Block) -> None:
        """Emit a block's statements (assumes braces/scope already handled)."""
        for stmt in block.statements:
            self._stmt(stmt)

    def _stmt_Block(self, stmt: nodes.Block) -> None:
        self._emit("{")
        self.indent += 1
        self._push_frame(stmt.statements)
        self._block_body(stmt)
        self._pop_frame()
        self.indent -= 1
        self._emit("}")

    def _stmt_Let(self, stmt: nodes.Let) -> None:
        self._emit(f"let {_js_name(stmt.name)} = {self._expr(stmt.value)};")

    def _stmt_ConstDecl(self, stmt: nodes.ConstDecl) -> None:
        self._emit(f"let {_js_name(stmt.name)} = {self._expr(stmt.value)};")

    def _stmt_FnDecl(self, stmt: nodes.FnDecl) -> None:
        js = _js_name(stmt.name)
        params = ", ".join(_js_name(p) for p in stmt.params)
        self._emit(f"let {js} = function {js}({params}) {{")
        self._function_body(stmt.params, stmt.body)
        self.lines[-1] += ";"  # terminate the declaration after the closing brace

    def _function_body(self, params, body: nodes.Block, method: bool = False,
                       prelude: list[str] | None = None) -> None:
        """Emit the inside of a JS function/method body (braces already open)."""
        saved_loop = self.loop_depth
        self.loop_depth = 0
        self.func_depth += 1
        self._push_frame(body.statements, extra_declared=params, method=method)
        self.indent += 1
        for line in prelude or []:
            self._emit(line)
        self._block_body(body)
        self._pop_frame()
        self.indent -= 1
        self.func_depth -= 1
        self.loop_depth = saved_loop
        self._emit("}")

    def _stmt_ExprStmt(self, stmt: nodes.ExprStmt) -> None:
        self._emit(f"{self._expr(stmt.expr)};")

    def _stmt_If(self, stmt: nodes.If) -> None:
        self._emit(f"if (__ztruthy({self._expr(stmt.condition)})) {{")
        self.indent += 1
        self._push_frame(stmt.then_branch.statements)
        self._block_body(stmt.then_branch)
        self._pop_frame()
        self.indent -= 1
        else_branch = stmt.else_branch
        if else_branch is not None:
            if isinstance(else_branch, nodes.If):
                # `} else if (...) {` — emit the nested if with a joined brace.
                self._emit("} else " + self._if_head(else_branch))
                self._if_rest(else_branch)
            else:
                self._emit("} else {")
                self.indent += 1
                self._push_frame(else_branch.statements)
                self._block_body(else_branch)
                self._pop_frame()
                self.indent -= 1
                self._emit("}")
                return
            return
        self._emit("}")

    def _if_head(self, stmt: nodes.If) -> str:
        return f"if (__ztruthy({self._expr(stmt.condition)})) {{"

    def _if_rest(self, stmt: nodes.If) -> None:
        self.indent += 1
        self._push_frame(stmt.then_branch.statements)
        self._block_body(stmt.then_branch)
        self._pop_frame()
        self.indent -= 1
        else_branch = stmt.else_branch
        if else_branch is None:
            self._emit("}")
        elif isinstance(else_branch, nodes.If):
            self._emit("} else " + self._if_head(else_branch))
            self._if_rest(else_branch)
        else:
            self._emit("} else {")
            self.indent += 1
            self._push_frame(else_branch.statements)
            self._block_body(else_branch)
            self._pop_frame()
            self.indent -= 1
            self._emit("}")

    def _stmt_While(self, stmt: nodes.While) -> None:
        self._emit(f"while (__ztruthy({self._expr(stmt.condition)})) {{")
        self.indent += 1
        self.loop_depth += 1
        self._push_frame(stmt.body.statements)
        self._block_body(stmt.body)
        self._pop_frame()
        self.loop_depth -= 1
        self.indent -= 1
        self._emit("}")

    def _stmt_For(self, stmt: nodes.For) -> None:
        iterable = self._expr(stmt.iterable)
        var = _js_name(stmt.var)
        self._emit(f"for (const {var} of __ziterate({iterable}, {self._pos(stmt)})) {{")
        self.indent += 1
        self.loop_depth += 1
        declared, consts = _prescan(stmt.body.statements)
        declared.add(stmt.var)
        self.frames.append({"declared": declared, "consts": consts, "method": False})
        self._block_body(stmt.body)
        self._pop_frame()
        self.loop_depth -= 1
        self.indent -= 1
        self._emit("}")

    def _stmt_Return(self, stmt: nodes.Return) -> None:
        if self.func_depth == 0:
            raise TranspileError("'return' outside a function", stmt.line, stmt.col)
        if stmt.value is None:
            self._emit("return null;")
        else:
            self._emit(f"return {self._expr(stmt.value)};")

    def _stmt_Break(self, stmt: nodes.Break) -> None:
        if self.loop_depth == 0:
            raise TranspileError("'break' outside a loop", stmt.line, stmt.col)
        self._emit("break;")

    def _stmt_Continue(self, stmt: nodes.Continue) -> None:
        if self.loop_depth == 0:
            raise TranspileError("'continue' outside a loop", stmt.line, stmt.col)
        self._emit("continue;")

    def _stmt_Throw(self, stmt: nodes.Throw) -> None:
        self._emit(f"__zthrowval({self._expr(stmt.value)});")

    def _stmt_Try(self, stmt: nodes.Try) -> None:
        self._emit("try {")
        self.indent += 1
        self._push_frame(stmt.body.statements)
        self._block_body(stmt.body)
        self._pop_frame()
        self.indent -= 1
        if stmt.catch_body is not None:
            self._emit("} catch (__ze) {")
            self.indent += 1
            declared, consts = _prescan(stmt.catch_body.statements)
            if stmt.catch_name:
                declared.add(stmt.catch_name)
            self.frames.append({"declared": declared, "consts": consts, "method": False})
            if stmt.catch_name:
                self._emit(f"const {_js_name(stmt.catch_name)} = __zcaught(__ze);")
            else:
                self._emit("__zcaught(__ze);")
            self._block_body(stmt.catch_body)
            self._pop_frame()
            self.indent -= 1
        if stmt.finally_body is not None:
            self._emit("} finally {")
            self.indent += 1
            self._push_frame(stmt.finally_body.statements)
            self._block_body(stmt.finally_body)
            self._pop_frame()
            self.indent -= 1
        self._emit("}")

    def _stmt_Import(self, stmt: nodes.Import) -> None:
        if stmt.path not in _WEB_MODULES:
            raise TranspileError(
                f"import of '{stmt.path}' is not supported in the web build; "
                "only builtin modules (math, json, time, random, game3d, fs) are available",
                stmt.line, stmt.col,
            )
        self._emit(f"let {_js_name(stmt.alias)} = __zimport({_js_string(stmt.path)}, {self._pos(stmt)});")

    def _discard_call_args(self, args_code: list[str]) -> str:
        """Expression evaluating args for side effects, returning null."""
        if not args_code:
            return "null"
        return "(" + ", ".join(args_code) + ", null)"

    def _stmt_Assign(self, stmt: nodes.Assign) -> None:
        op = stmt.op
        binop = op[:-1] if op != "=" else None  # "+=" -> "+"
        target = stmt.target
        if isinstance(target, nodes.Variable):
            self._assign_variable(stmt, target, binop)
        elif isinstance(target, nodes.Index):
            obj_t, idx_t = self._temp(), self._temp()
            self._emit(f"const {obj_t} = {self._expr(target.obj)};")
            self._emit(f"const {idx_t} = {self._expr(target.index)};")
            if binop is None:
                value = self._expr(stmt.value)
            else:
                old_t, rhs_t = self._temp(), self._temp()
                self._emit(f"const {old_t} = __zindex({obj_t}, {idx_t}, {self._pos(target)});")
                self._emit(f"const {rhs_t} = {self._expr(stmt.value)};")
                value = f"__zbinop({_js_string(binop)}, {old_t}, {rhs_t}, {self._pos(stmt)})"
            self._emit(f"__zsetindex({obj_t}, {idx_t}, {value}, {self._pos(stmt)});")
        elif isinstance(target, nodes.Member):
            if isinstance(target.obj, nodes.Super):
                if not self.class_stack:
                    self._emit(f"{self._error_expr(chr(39) + 'super' + chr(39) + ' used outside a method', target)};")
                    return
                obj_code = "__zself"
            else:
                obj_code = self._expr(target.obj)
            obj_t = self._temp()
            self._emit(f"const {obj_t} = {obj_code};")
            if binop is None:
                value = self._expr(stmt.value)
            else:
                old_t, rhs_t = self._temp(), self._temp()
                self._emit(f"const {old_t} = __zgetmember({obj_t}, {_js_string(target.name)}, {self._pos(target)});")
                self._emit(f"const {rhs_t} = {self._expr(stmt.value)};")
                value = f"__zbinop({_js_string(binop)}, {old_t}, {rhs_t}, {self._pos(stmt)})"
            self._emit(f"__zsetmember({obj_t}, {_js_string(target.name)}, {value}, {self._pos(stmt)});")
        else:
            raise TranspileError("unsupported assignment target", stmt.line, stmt.col)

    def _assign_variable(self, stmt: nodes.Assign, target: nodes.Variable, binop) -> None:
        name = target.name
        resolved = self._resolve(name)
        if resolved == "const":
            if binop is None:
                rhs_t = self._temp()
                self._emit(f"const {rhs_t} = {self._expr(stmt.value)};")
            else:
                self._emit(f"{self._error_expr(f'cannot assign to constant {chr(39)}{name}{chr(39)}', stmt)};")
                return
            self._emit(f"{self._error_expr(f'cannot assign to constant {chr(39)}{name}{chr(39)}', stmt)};")
            return
        if resolved == "builtin":
            lhs = f"__ZBUILTINS[{_js_string(name)}]"
            if binop is None:
                self._emit(f"{lhs} = {self._expr(stmt.value)};")
            else:
                self._emit(f"{lhs} = __zbinop({_js_string(binop)}, {lhs}, {self._expr(stmt.value)}, {self._pos(stmt)});")
            return
        if resolved is None:
            if binop is None:
                rhs_t = self._temp()
                self._emit(f"const {rhs_t} = {self._expr(stmt.value)};")
            self._emit(f"{self._error_expr(f'undefined variable {chr(39)}{name}{chr(39)}', stmt)};")
            return
        js = _js_name(name)
        if binop is None:
            self._emit(f"{js} = {self._expr(stmt.value)};")
        else:
            self._emit(f"{js} = __zbinop({_js_string(binop)}, {js}, {self._expr(stmt.value)}, {self._pos(stmt)});")

    def _stmt_ClassDecl(self, stmt: nodes.ClassDecl) -> None:
        js = _js_name(stmt.name)
        has_super = stmt.superclass is not None
        methods = {m.name: m for m in stmt.methods}
        if "constructor" in methods:
            raise TranspileError(
                "a method named 'constructor' is not supported in the web build",
                stmt.line, stmt.col,
            )
        init = methods.get("init")
        header = f"class {js}"
        if has_super:
            header += f" extends ({self._expr(stmt.superclass)})"
        header += " {"
        self._emit(header)
        self.indent += 1

        # Constructor from `init` (if any), honoring the super.init() heuristic.
        if init is not None:
            params = ", ".join(_js_name(p) for p in init.params)
            body_stmts = list(init.body.statements)
            discard_super_init = False
            leading_super_init = (
                bool(body_stmts)
                and isinstance(body_stmts[0], nodes.ExprStmt)
                and isinstance(body_stmts[0].expr, nodes.Call)
                and isinstance(body_stmts[0].expr.callee, nodes.Member)
                and isinstance(body_stmts[0].expr.callee.obj, nodes.Super)
                and body_stmts[0].expr.callee.name == "init"
            )
            self.class_stack.append(
                {"has_super": has_super, "discard_super_init": False}
            )
            self._emit(f"constructor({params}) {{")
            # Frame first: super(...) arguments must resolve constructor params.
            if has_super and leading_super_init:
                body_stmts = body_stmts[1:]
            saved_loop = self.loop_depth
            self.loop_depth = 0
            self.func_depth += 1
            declared, consts = _prescan(body_stmts)
            declared.update(init.params)
            self.frames.append({"declared": declared, "consts": consts, "method": True})
            self.indent += 1
            if has_super and leading_super_init:
                call = init.body.statements[0].expr
                args_code = ", ".join(self._expr(a) for a in call.args)
                self._emit(f"super({args_code});")
                self.class_stack[-1]["discard_super_init"] = True
            elif has_super:
                self._emit("super();")
                self.class_stack[-1]["discard_super_init"] = (
                    _contains_super_init_call(init.body.statements)
                )
            self._emit("const __zself = this;")
            for s in body_stmts:
                self._stmt(s)
            self._pop_frame()
            self.indent -= 1
            self.func_depth -= 1
            self.loop_depth = saved_loop
            self._emit("}")
            self.class_stack.pop()
        elif has_super:
            self._emit("constructor(...args) { super(...args); }")

        for method in stmt.methods:
            if method.name == "init":
                continue
            params = ", ".join(_js_name(p) for p in method.params)
            self._emit(f"{method.name}({params}) {{")
            self.class_stack.append({"has_super": has_super, "discard_super_init": False})
            self._function_body(
                method.params, method.body, method=True,
                prelude=["const __zself = this;"],
            )
            self.class_stack.pop()
        self.indent -= 1
        self._emit("}")
        self._emit(f"{js}.__zwozClass = true;")
        if init is not None:
            self._emit(f"{js}.__zwozCtorExplicit = true;")
            self._emit(f"{js}.__zwozCtorArity = {len(init.params)};")

    # -- expressions -----------------------------------------------------------
    def _expr(self, expr) -> str:
        handler = getattr(self, f"_expr_{type(expr).__name__}", None)
        if handler is None:
            raise TranspileError(
                f"unsupported expression {type(expr).__name__} in web build",
                expr.line, expr.col,
            )
        return handler(expr)

    def _expr_Literal(self, expr: nodes.Literal) -> str:
        return _js_literal(expr.value, expr)

    def _expr_Variable(self, expr: nodes.Variable) -> str:
        name = expr.name
        if name == "self":
            # Nearest declaration wins; a method boundary binds __zself.
            for frame in reversed(self.frames):
                if "self" in frame["declared"]:
                    return _js_name("self")
                if frame["method"]:
                    return "__zself"
        resolved = self._resolve(name)
        if resolved in ("var", "const"):
            return _js_name(name)
        if resolved == "builtin":
            return f"__ZBUILTINS[{_js_string(name)}]"
        return f"({self._error_expr(f'undefined variable {chr(39)}{name}{chr(39)}', expr)})"

    def _expr_Binary(self, expr: nodes.Binary) -> str:
        left = self._expr(expr.left)
        right = self._expr(expr.right)
        return f"__zbinop({_js_string(expr.op)}, {left}, {right}, {self._pos(expr)})"

    def _expr_Logical(self, expr: nodes.Logical) -> str:
        left = self._expr(expr.left)
        right = self._expr(expr.right)
        if expr.op == "&&":
            return f"(__ztruthy({left}) ? __ztruthy({right}) : false)"
        return f"(__ztruthy({left}) ? true : __ztruthy({right}))"

    def _expr_Unary(self, expr: nodes.Unary) -> str:
        operand = self._expr(expr.operand)
        if expr.op == "!":
            return f"(!(__ztruthy({operand})))"
        return f"__zneg({operand}, {self._pos(expr)})"

    def _super_call_code(self, expr: nodes.Call) -> str:
        """Emit code for `super.name(args)` in the current class context."""
        args_code = [self._expr(a) for a in expr.args]
        ctx = self.class_stack[-1] if self.class_stack else None
        if ctx is None:
            joined = ", ".join(args_code + [f"__zerr({_js_string(chr(39) + 'super' + chr(39) + ' used outside a method')}, {self._pos(expr)})"])
            return f"({joined})"
        if not ctx["has_super"]:
            joined = ", ".join(args_code + [f"__zerr({_js_string(chr(39) + 'super' + chr(39) + ' used in a class with no superclass')}, {self._pos(expr)})"])
            return f"({joined})"
        if expr.callee.name == "init" and ctx["discard_super_init"]:
            return self._discard_call_args(args_code)
        args_js = ", ".join(args_code)
        return f"__zsupercall(__zself, {_js_string(expr.callee.name)}, [{args_js}], {self._pos(expr)})"

    def _expr_Call(self, expr: nodes.Call) -> str:
        callee = expr.callee
        if isinstance(callee, nodes.Member) and isinstance(callee.obj, nodes.Super):
            return self._super_call_code(expr)
        callee_code = self._expr(callee)
        args_code = ", ".join(self._expr(a) for a in expr.args)
        return f"__zcall({callee_code}, [{args_code}], {self._pos(expr)})"

    def _expr_Index(self, expr: nodes.Index) -> str:
        return f"__zindex({self._expr(expr.obj)}, {self._expr(expr.index)}, {self._pos(expr)})"

    def _expr_Member(self, expr: nodes.Member) -> str:
        if isinstance(expr.obj, nodes.Super):
            ctx = self.class_stack[-1] if self.class_stack else None
            if ctx is None:
                return f"({self._error_expr(chr(39) + 'super' + chr(39) + ' used outside a method', expr)})"
            if not ctx["has_super"]:
                return f"({self._error_expr(chr(39) + 'super' + chr(39) + ' used in a class with no superclass', expr)})"
            return f"__zsupermember(__zself, {_js_string(expr.name)}, {self._pos(expr)})"
        return f"__zgetmember({self._expr(expr.obj)}, {_js_string(expr.name)}, {self._pos(expr)})"

    def _expr_Super(self, expr: nodes.Super) -> str:
        if self.class_stack:
            return f"({self._error_expr(chr(39) + 'super' + chr(39) + ' must be used as super.name(...) in the web build', expr)})"
        return f"({self._error_expr(chr(39) + 'super' + chr(39) + ' used outside a method', expr)})"

    def _expr_ListLit(self, expr: nodes.ListLit) -> str:
        items = ", ".join(self._expr(i) for i in expr.items)
        return f"[{items}]"

    def _expr_DictLit(self, expr: nodes.DictLit) -> str:
        pairs = ", ".join(
            f"[{self._expr(k)}, {self._expr(v)}]" for k, v in expr.pairs
        )
        return f"__zdict([{pairs}], {self._pos(expr)})"

    def _expr_FuncExpr(self, expr: nodes.FuncExpr) -> str:
        params = ", ".join(_js_name(p) for p in expr.params)
        # Capture current lines to render the function inline.
        saved = self.lines
        buffer: list[str] = []
        self.lines = buffer
        self._emit(f"function ({params}) {{")
        self._function_body(expr.params, expr.body)
        self.lines = saved
        # buffer[0] is the header line (with transpiler indent); normalize.
        parts = []
        for i, line in enumerate(buffer):
            stripped = line.strip()
            if i == 0:
                parts.append(stripped)
            elif i == len(buffer) - 1:
                parts.append("}")
            else:
                parts.append("    " + stripped)
        return " ".join(parts)

    def _expr_Ternary(self, expr: nodes.Ternary) -> str:
        return (
            f"(__ztruthy({self._expr(expr.condition)}) "
            f"? {self._expr(expr.then_expr)} : {self._expr(expr.else_expr)})"
        )

    def _expr_StringInterp(self, expr: nodes.StringInterp) -> str:
        if not expr.parts:
            return '""'
        pieces = []
        for part in expr.parts:
            if isinstance(part, nodes.Literal):
                pieces.append(_js_string(str(part.value)))
            else:
                pieces.append(f"__zdisplay({self._expr(part)})")
        return "(" + " + ".join(pieces) + ")"

    def _expr_ListComp(self, expr: nodes.ListComp) -> str:
        var = _js_name(expr.var)
        iterable_code = self._expr(expr.iterable)  # evaluated in the outer scope
        self.frames.append(
            {"declared": {expr.var}, "consts": set(), "method": False}
        )
        condition_code = (
            self._expr(expr.condition) if expr.condition is not None else None
        )
        body_code = self._expr(expr.expr)
        self._pop_frame()
        parts = [
            "const __zout = [];",
            f"for (const {var} of __ziterate({iterable_code}, {self._pos(expr)})) {{",
        ]
        if condition_code is not None:
            parts.append(f"if (!(__ztruthy({condition_code}))) continue;")
        parts.append(f"__zout.push({body_code});")
        parts.append("}")
        parts.append("return __zout;")
        return "(function () { " + " ".join(parts) + " })()"


def transpile(program: nodes.Program) -> str:
    """Translate a parsed Zwoz program into JavaScript source text."""
    return _Transpiler().transpile_program(program)


def transpile_source(source: str) -> str:
    """Parse Zwoz source and translate it to JavaScript."""
    return transpile(parse(source))
