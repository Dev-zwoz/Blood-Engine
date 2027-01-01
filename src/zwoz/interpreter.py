"""Tree-walking interpreter for Zwoz.

Values map onto Python values: int, float, str, bool, None (nil), list, dict,
plus Closure/BuiltinFunction objects. Only `false` and `nil` are falsey.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Callable, Iterable, TextIO

from . import nodes
from .errors import ZwozRuntimeError
from .parser import parse
from .parser import parse


# -- control-flow signals (internal) -----------------------------------------

class _ReturnSignal(Exception):
    def __init__(self, value, node):
        self.value = value
        self.node = node


class _BreakSignal(Exception):
    def __init__(self, node):
        self.node = node


class _ContinueSignal(Exception):
    def __init__(self, node):
        self.node = node


class _ThrowSignal(Exception):
    def __init__(self, value, node):
        self.value = value
        self.node = node


class ExitSignal(Exception):
    """Raised by the `exit()` builtin; the CLI turns it into a process exit code."""

    def __init__(self, code: int = 0):
        self.code = code


# -- value helpers --------------------------------------------------------------

def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_truthy(value) -> bool:
    """Only `false` and `nil` are falsey in Zwoz."""
    return value is not None and value is not False


def type_name(value) -> str:
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    if isinstance(value, Module):
        return "module"
    if isinstance(value, ClassVal):
        return "class"
    if isinstance(value, Instance):
        return value.klass.name
    if isinstance(value, SuperProxy):
        return "super"
    if isinstance(value, (Closure, BuiltinFunction, BoundMethod)):
        return "function"
    return type(value).__name__


def values_equal(a, b) -> bool:
    """Deep, type-aware equality (`1 == true` is false, `1 == 1.0` is true)."""
    if isinstance(a, (Closure, BuiltinFunction, BoundMethod, Module, ClassVal, Instance, SuperProxy)) or isinstance(b, (Closure, BuiltinFunction, BoundMethod, Module, ClassVal, Instance, SuperProxy)):
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if is_number(a) and is_number(b):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(values_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return len(a) == len(b) and all(
            key in b and values_equal(value, b[key]) for key, value in a.items()
        )
    return a == b


def _quote(text: str) -> str:
    out = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
    )
    return f'"{out}"'


def stringify(value, nested: bool = False) -> str:
    """Human-readable form used by `print` (top-level strings print bare)."""
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _quote(value) if nested else value
    if isinstance(value, list):
        return "[" + ", ".join(stringify(item, nested=True) for item in value) + "]"
    if isinstance(value, dict):
        items = ", ".join(
            f"{stringify(key, nested=True)}: {stringify(item, nested=True)}"
            for key, item in value.items()
        )
        return "{" + items + "}"
    if isinstance(value, Module):
        return f"<module {value.name}>"
    if isinstance(value, ClassVal):
        return f"<class {value.name}>"
    if isinstance(value, Instance):
        return f"<{value.klass.name} instance>"
    if isinstance(value, BoundMethod):
        return f"<bound method {value.closure.name or 'anonymous'}>"
    if isinstance(value, SuperProxy):
        return "<super>"
    if isinstance(value, Closure):
        return f"<fn {value.name or 'anonymous'}>"
    if isinstance(value, BuiltinFunction):
        return f"<builtin {value.name}>"
    return str(value)


# -- environments and functions -------------------------------------------------

class Environment:
    """A lexical scope: a dict plus a link to the enclosing scope."""

    def __init__(self, parent: "Environment | None" = None):
        self.vars: dict[str, object] = {}
        self.consts: set[str] = set()
        self.parent = parent

    def define(self, name: str, value, const: bool = False) -> None:
        self.vars[name] = value
        if const:
            self.consts.add(name)
        else:
            self.consts.discard(name)

    def get(self, name: str, node=None):
        env: Environment | None = self
        while env is not None:
            if name in env.vars:
                return env.vars[name]
            env = env.parent
        raise ZwozRuntimeError(
            f"undefined variable '{name}'",
            getattr(node, "line", None),
            getattr(node, "col", None),
        )

    def assign(self, name: str, value, node=None) -> None:
        env: Environment | None = self
        while env is not None:
            if name in env.vars:
                if name in env.consts:
                    raise ZwozRuntimeError(
                        f"cannot assign to constant '{name}'",
                        getattr(node, "line", None),
                        getattr(node, "col", None),
                    )
                env.vars[name] = value
                return
            env = env.parent
        raise ZwozRuntimeError(
            f"undefined variable '{name}'",
            getattr(node, "line", None),
            getattr(node, "col", None),
        )


class Closure:
    def __init__(
        self,
        name,
        params,
        body,
        env: Environment,
        param_types=None,
        return_type=None,
    ):
        self.name = name  # str | None
        self.params = params  # list[str]
        self.body = body  # Block node
        self.env = env  # defining environment (captured)
        self.param_types = list(param_types) if param_types else []
        self.return_type = return_type  # str | None


class BuiltinFunction:
    # func signature: (interpreter, args: list, node) -> value
    def __init__(self, name: str, func: Callable):
        self.name = name
        self.func = func


class Module:
    """An imported Zwoz file (or builtin stdlib module). Attributes are its globals."""

    def __init__(self, name: str, env: Environment | None = None, attrs: dict | None = None):
        self.name = name
        self._env = env
        self._attrs: dict = attrs if attrs is not None else {}

    @property
    def attrs(self) -> dict:
        return self._env.vars if self._env is not None else self._attrs


class ClassVal:
    """A Zwoz class: a name, an optional superclass, and named method closures."""

    def __init__(self, name: str, superclass, methods: dict):
        self.name = name
        self.superclass = superclass  # ClassVal | None
        self.methods = methods  # dict[str, Closure]


class Instance:
    """An object created from a ClassVal, with its own fields dict."""

    def __init__(self, klass: ClassVal):
        self.klass = klass
        self.fields: dict = {}


class BoundMethod:
    """A method closure bound to an instance (defines `self`/`super` when called)."""

    def __init__(self, instance: Instance, closure: Closure, defining_class):
        self.instance = instance
        self.closure = closure
        self.defining_class = defining_class  # ClassVal where the method was found


class SuperProxy:
    """What `super` evaluates to inside a method: search starts at `start_class`."""

    def __init__(self, instance: Instance, start_class):
        self.instance = instance
        self.start_class = start_class  # ClassVal | None


# -- interpreter ------------------------------------------------------------------

_COMPOUND_OPS = {"+=": "+", "-=": "-", "*=": "*", "/=": "/", "%=": "%"}

STRING_METHODS = {
    "upper", "lower", "trim", "strip", "title", "capitalize", "reverse",
    "split", "join", "replace", "starts_with", "ends_with", "contains", "find",
}

LIST_METHODS = {
    "append", "push", "pop", "map", "filter", "reduce",
    "contains", "includes", "index", "join", "reverse", "sort",
}


class Interpreter:
    def __init__(
        self,
        output: TextIO | None = None,
        input_provider: Callable[[str], str | None] | None = None,
        script_args: Iterable[str] | None = None,
        source_dir=None,
    ):
        self.output: TextIO = output if output is not None else sys.stdout
        self._input_provider = input_provider
        self.script_args = list(script_args) if script_args is not None else []
        self.source_dir: Path = (
            Path(source_dir).resolve() if source_dir is not None else Path.cwd()
        )
        self._module_cache: dict[str, Module] = {}
        self._dir_stack: list[Path] = []
        self.globals = self._make_globals()
        if sys.getrecursionlimit() < 10000:
            sys.setrecursionlimit(10000)

    # -- errors -----------------------------------------------------------------
    def _error(self, message: str, node=None):
        raise ZwozRuntimeError(
            message,
            getattr(node, "line", None),
            getattr(node, "col", None),
        )

    def _display(self, value) -> str:
        """Top-level formatting for print/str: honors a class `str` method if defined."""
        if isinstance(value, Instance):
            found = self._find_method(value.klass, "str")
            if found is not None:
                closure, defining = found
                result = self._call_closure(
                    closure, [], None, bound_instance=value, defining_class=defining
                )
                if isinstance(result, str):
                    return result
                if result is not value:
                    return stringify(result)
        return stringify(value)

    # -- entry points -----------------------------------------------------------
    def execute(self, program: nodes.Program):
        """Run a whole program in the global scope; returns the last expression value."""
        return self._execute_statements(program.statements, self.globals)

    def _execute_statements(self, statements, env: Environment):
        try:
            result = None
            for statement in statements:
                result = self.execute_statement(statement, env)
            return result
        except _ReturnSignal as signal:
            self._error("'return' outside a function", signal.node)
        except _BreakSignal as signal:
            self._error("'break' outside a loop", signal.node)
        except _ContinueSignal as signal:
            self._error("'continue' outside a loop", signal.node)
        except _ThrowSignal as signal:
            self._error(f"uncaught throw: {self._display(signal.value)}", signal.node)

    def execute_statement(self, statement, env: Environment):
        """Run one statement; returns its value for expression statements (REPL aid)."""
        method = self._statement_handlers.get(type(statement))
        if method is None:  # pragma: no cover - parser only produces known nodes
            self._error(f"unsupported statement {type(statement).__name__}", statement)
        return method(self, statement, env)

    # -- statements ---------------------------------------------------------------
    def _exec_let(self, stmt: nodes.Let, env: Environment):
        env.define(stmt.name, self._eval(stmt.value, env))
        return None

    def _exec_assign(self, stmt: nodes.Assign, env: Environment):
        if isinstance(stmt.target, nodes.Variable):
            name = stmt.target.name
            if stmt.op == "=":
                value = self._eval(stmt.value, env)
            else:
                current = env.get(name, stmt.target)
                rhs = self._eval(stmt.value, env)
                value = self._binary(_COMPOUND_OPS[stmt.op], current, rhs, stmt)
            env.assign(name, value, stmt.target)
            return None

        if isinstance(stmt.target, nodes.Member):
            obj = self._eval(stmt.target.obj, env)
            if stmt.op == "=":
                value = self._eval(stmt.value, env)
            else:
                current = self._get_member(obj, stmt.target.name, stmt.target)
                rhs = self._eval(stmt.value, env)
                value = self._binary(_COMPOUND_OPS[stmt.op], current, rhs, stmt)
            self._member_set(obj, stmt.target.name, value, stmt)
            return None

        # Index target
        target: nodes.Index = stmt.target
        obj = self._eval(target.obj, env)
        index = self._eval(target.index, env)
        if stmt.op == "=":
            value = self._eval(stmt.value, env)
        else:
            current = self._index_get(obj, index, target)
            rhs = self._eval(stmt.value, env)
            value = self._binary(_COMPOUND_OPS[stmt.op], current, rhs, stmt)
        self._index_set(obj, index, value, stmt)
        return None

    def _exec_expr_stmt(self, stmt: nodes.ExprStmt, env: Environment):
        return self._eval(stmt.expr, env)

    def _exec_block_stmt(self, stmt: nodes.Block, env: Environment):
        self._exec_block(stmt, env, new_scope=True)
        return None

    def _exec_if(self, stmt: nodes.If, env: Environment):
        if is_truthy(self._eval(stmt.condition, env)):
            self._exec_block(stmt.then_branch, env, new_scope=True)
        elif stmt.else_branch is not None:
            if isinstance(stmt.else_branch, nodes.If):
                self.execute_statement(stmt.else_branch, env)
            else:
                self._exec_block(stmt.else_branch, env, new_scope=True)
        return None

    def _exec_while(self, stmt: nodes.While, env: Environment):
        while is_truthy(self._eval(stmt.condition, env)):
            try:
                self._exec_block(stmt.body, env, new_scope=True)
            except _ContinueSignal:
                continue
            except _BreakSignal:
                break
        return None

    def _exec_for(self, stmt: nodes.For, env: Environment):
        iterable = self._eval(stmt.iterable, env)
        items = self._iterate(iterable, stmt)
        for item in items:
            loop_env = Environment(parent=env)
            loop_env.define(stmt.var, item)
            try:
                self._exec_block(stmt.body, loop_env, new_scope=False)
            except _ContinueSignal:
                continue
            except _BreakSignal:
                break
        return None

    def _exec_fn_decl(self, stmt: nodes.FnDecl, env: Environment):
        env.define(stmt.name, Closure(stmt.name, stmt.params, stmt.body, env, stmt.param_types, stmt.return_type))
        return None

    def _exec_return(self, stmt: nodes.Return, env: Environment):
        value = self._eval(stmt.value, env) if stmt.value is not None else None
        raise _ReturnSignal(value, stmt)

    def _exec_break(self, stmt: nodes.Break, env: Environment):
        raise _BreakSignal(stmt)

    def _exec_continue(self, stmt: nodes.Continue, env: Environment):
        raise _ContinueSignal(stmt)

    def _exec_const(self, stmt: nodes.ConstDecl, env: Environment):
        env.define(stmt.name, self._eval(stmt.value, env), const=True)
        return None

    def _exec_throw(self, stmt: nodes.Throw, env: Environment):
        raise _ThrowSignal(self._eval(stmt.value, env), stmt)

    def _exec_catch(self, stmt: nodes.Try, env: Environment, value):
        catch_env = Environment(parent=env)
        if stmt.catch_name:
            catch_env.define(stmt.catch_name, value)
        self._exec_block(stmt.catch_body, catch_env, new_scope=True)

    def _exec_try(self, stmt: nodes.Try, env: Environment):
        try:
            try:
                self._exec_block(stmt.body, env, new_scope=True)
            except _ThrowSignal as signal:
                if stmt.catch_body is None:
                    raise
                self._exec_catch(stmt, env, signal.value)
            except ZwozRuntimeError as exc:
                if stmt.catch_body is None:
                    raise
                self._exec_catch(
                    stmt,
                    env,
                    {
                        "message": exc.message,
                        "type": type(exc).__name__,
                        "line": exc.line,
                        "col": exc.col,
                    },
                )
        finally:
            if stmt.finally_body is not None:
                self._exec_block(stmt.finally_body, env, new_scope=True)
        return None

    def _exec_class(self, stmt: nodes.ClassDecl, env: Environment):
        superclass = None
        if stmt.superclass is not None:
            superclass = self._eval(stmt.superclass, env)
            if not isinstance(superclass, ClassVal):
                self._error(
                    f"superclass of {stmt.name} must be a class, got {type_name(superclass)}",
                    stmt,
                )
        methods = {
            method.name: Closure(
                method.name,
                method.params,
                method.body,
                env,
                method.param_types,
                method.return_type,
            )
            for method in stmt.methods
        }
        env.define(stmt.name, ClassVal(stmt.name, superclass, methods))
        return None

    def _exec_import(self, stmt: nodes.Import, env: Environment):
        env.define(stmt.alias, self._load_module(stmt.path, stmt))
        return None

    _statement_handlers = {
        nodes.Let: _exec_let,
        nodes.Assign: _exec_assign,
        nodes.ExprStmt: _exec_expr_stmt,
        nodes.Block: _exec_block_stmt,
        nodes.If: _exec_if,
        nodes.While: _exec_while,
        nodes.For: _exec_for,
        nodes.FnDecl: _exec_fn_decl,
        nodes.Return: _exec_return,
        nodes.Break: _exec_break,
        nodes.Continue: _exec_continue,
        nodes.ConstDecl: _exec_const,
        nodes.Import: _exec_import,
        nodes.Try: _exec_try,
        nodes.Throw: _exec_throw,
        nodes.ClassDecl: _exec_class,
    }

    def _exec_block(self, block: nodes.Block, env: Environment, new_scope: bool = True):
        scope = Environment(parent=env) if new_scope else env
        for statement in block.statements:
            self.execute_statement(statement, scope)

    def _iterate(self, value, node) -> list:
        if isinstance(value, list):
            return list(value)
        if isinstance(value, str):
            return list(value)
        if isinstance(value, dict):
            return list(value.keys())
        self._error(
            f"{type_name(value)} is not iterable (expected list, string, or dict)", node
        )
        return []  # unreachable; _error raises

    # -- expressions --------------------------------------------------------------
    def _eval(self, node, env: Environment):
        method = self._expr_handlers.get(type(node))
        if method is None:  # pragma: no cover
            self._error(f"unsupported expression {type(node).__name__}", node)
        return method(self, node, env)

    def _eval_literal(self, node: nodes.Literal, env: Environment):
        return node.value

    def _eval_variable(self, node: nodes.Variable, env: Environment):
        return env.get(node.name, node)

    def _eval_binary(self, node: nodes.Binary, env: Environment):
        left = self._eval(node.left, env)
        right = self._eval(node.right, env)
        return self._binary(node.op, left, right, node)

    def _eval_logical(self, node: nodes.Logical, env: Environment):
        left = self._eval(node.left, env)
        if node.op == "||":
            if is_truthy(left):
                return True
            return is_truthy(self._eval(node.right, env))
        # &&
        if not is_truthy(left):
            return False
        return is_truthy(self._eval(node.right, env))

    def _eval_unary(self, node: nodes.Unary, env: Environment):
        operand = self._eval(node.operand, env)
        if node.op == "!":
            return not is_truthy(operand)
        if node.op == "-":
            if is_number(operand):
                return -operand
            self._error(f"cannot negate {type_name(operand)}", node)
        self._error(f"unknown unary operator '{node.op}'", node)

    def _eval_call(self, node: nodes.Call, env: Environment):
        callee = self._eval(node.callee, env)
        args = [self._eval(arg, env) for arg in node.args]
        return self.call_value(callee, args, node)

    def _eval_index(self, node: nodes.Index, env: Environment):
        obj = self._eval(node.obj, env)
        index = self._eval(node.index, env)
        return self._index_get(obj, index, node)

    def _eval_list(self, node: nodes.ListLit, env: Environment):
        return [self._eval(item, env) for item in node.items]

    def _eval_dict(self, node: nodes.DictLit, env: Environment):
        result = {}
        for key_node, value_node in node.pairs:
            key = self._eval(key_node, env)
            self._check_hashable(key, node)
            result[key] = self._eval(value_node, env)
        return result

    def _eval_func(self, node: nodes.FuncExpr, env: Environment):
        return Closure(None, node.params, node.body, env, node.param_types, node.return_type)

    def _eval_member(self, node: nodes.Member, env: Environment):
        return self._get_member(self._eval(node.obj, env), node.name, node)

    def _eval_super(self, node: nodes.Super, env: Environment):
        try:
            return env.get("super", node)
        except ZwozRuntimeError:
            self._error("'super' used outside a method", node)

    def _eval_ternary(self, node: nodes.Ternary, env: Environment):
        if is_truthy(self._eval(node.condition, env)):
            return self._eval(node.then_expr, env)
        return self._eval(node.else_expr, env)

    def _eval_string_interp(self, node: nodes.StringInterp, env: Environment):
        pieces = []
        for part in node.parts:
            if isinstance(part, nodes.Literal):
                pieces.append(part.value)
            else:
                pieces.append(self._display(self._eval(part, env)))
        return "".join(pieces)

    def _eval_list_comp(self, node: nodes.ListComp, env: Environment):
        result = []
        for item in self._iterate(self._eval(node.iterable, env), node):
            loop_env = Environment(parent=env)
            loop_env.define(node.var, item)
            if node.condition is not None and not is_truthy(
                self._eval(node.condition, loop_env)
            ):
                continue
            result.append(self._eval(node.expr, loop_env))
        return result

    _expr_handlers = {
        nodes.Literal: _eval_literal,
        nodes.Variable: _eval_variable,
        nodes.Binary: _eval_binary,
        nodes.Logical: _eval_logical,
        nodes.Unary: _eval_unary,
        nodes.Call: _eval_call,
        nodes.Index: _eval_index,
        nodes.ListLit: _eval_list,
        nodes.DictLit: _eval_dict,
        nodes.FuncExpr: _eval_func,
        nodes.Member: _eval_member,
        nodes.Super: _eval_super,
        nodes.Ternary: _eval_ternary,
        nodes.StringInterp: _eval_string_interp,
        nodes.ListComp: _eval_list_comp,
    }

    # -- operations -------------------------------------------------------------
    def _binary(self, op: str, left, right, node):
        if op == "==":
            return values_equal(left, right)
        if op == "!=":
            return not values_equal(left, right)

        if op in ("<", "<=", ">", ">="):
            comparable = (is_number(left) and is_number(right)) or (
                isinstance(left, str) and isinstance(right, str)
            )
            if not comparable:
                self._error(
                    f"cannot compare {type_name(left)} with {type_name(right)} using '{op}'",
                    node,
                )
            if op == "<":
                return left < right
            if op == "<=":
                return left <= right
            if op == ">":
                return left > right
            return left >= right

        if op == "+":
            if is_number(left) and is_number(right):
                return left + right
            if isinstance(left, str) and isinstance(right, str):
                return left + right
            if isinstance(left, list) and isinstance(right, list):
                return left + right
            self._error(
                f"cannot add {type_name(left)} and {type_name(right)}", node
            )

        if op == "-":
            if is_number(left) and is_number(right):
                return left - right
            self._error(
                f"cannot subtract {type_name(right)} from {type_name(left)}", node
            )

        if op == "*":
            if is_number(left) and is_number(right):
                return left * right
            if isinstance(left, str) and isinstance(right, int) and not isinstance(right, bool):
                return left * right
            if isinstance(right, str) and isinstance(left, int) and not isinstance(left, bool):
                return left * right
            if isinstance(left, list) and isinstance(right, int) and not isinstance(right, bool):
                return left * right
            self._error(
                f"cannot multiply {type_name(left)} and {type_name(right)}", node
            )

        if op == "/":
            if is_number(left) and is_number(right):
                if right == 0:
                    self._error("division by zero", node)
                return left / right
            self._error(
                f"cannot divide {type_name(left)} by {type_name(right)}", node
            )

        if op == "%":
            if is_number(left) and is_number(right):
                if right == 0:
                    self._error("division by zero", node)
                return left % right
            self._error(
                f"cannot take {type_name(left)} modulo {type_name(right)}", node
            )

        if op == "**":
            if is_number(left) and is_number(right):
                try:
                    result = left ** right
                except (OverflowError, ZeroDivisionError):
                    self._error(f"cannot compute {left} ** {right}", node)
                if isinstance(result, complex):
                    self._error("result is not a real number", node)
                return result
            self._error(
                f"cannot raise {type_name(left)} to {type_name(right)}", node
            )

        self._error(f"unknown operator '{op}'", node)

    def _check_hashable(self, key, node):
        if isinstance(key, (list, dict, Closure, BuiltinFunction)):
            self._error(f"unhashable dictionary key type: {type_name(key)}", node)

    def _index_normalize(self, seq_type: str, length: int, index, node) -> int:
        if not isinstance(index, int) or isinstance(index, bool):
            self._error(f"{seq_type} index must be an int, got {type_name(index)}", node)
        idx = index + length if index < 0 else index
        if idx < 0 or idx >= length:
            self._error(f"{seq_type} index out of range: {index}", node)
        return idx

    def _index_get(self, obj, index, node):
        if isinstance(obj, list):
            return obj[self._index_normalize("list", len(obj), index, node)]
        if isinstance(obj, str):
            return obj[self._index_normalize("string", len(obj), index, node)]
        if isinstance(obj, dict):
            self._check_hashable(index, node)
            try:
                return obj[index]
            except KeyError:
                self._error(f"dictionary has no key {stringify(index, nested=True)}", node)
        self._error(f"{type_name(obj)} is not indexable", node)

    def _index_set(self, obj, index, value, node):
        if isinstance(obj, list):
            obj[self._index_normalize("list", len(obj), index, node)] = value
            return
        if isinstance(obj, dict):
            self._check_hashable(index, node)
            obj[index] = value
            return
        if isinstance(obj, str):
            self._error("strings are immutable", node)
        self._error(f"{type_name(obj)} does not support index assignment", node)

    # -- member access --------------------------------------------------------------
    def _get_member(self, obj, name: str, node):
        if isinstance(obj, Module):
            if name in obj.attrs:
                return obj.attrs[name]
            self._error(f"module '{obj.name}' has no attribute '{name}'", node)
        if isinstance(obj, Instance):
            if name in obj.fields:
                return obj.fields[name]
            found = self._find_method(obj.klass, name)
            if found is not None:
                closure, defining = found
                return BoundMethod(obj, closure, defining)
            self._error(f"{obj.klass.name} object has no attribute '{name}'", node)
        if isinstance(obj, SuperProxy):
            if obj.start_class is None:
                self._error("'super' used in a class with no superclass", node)
            if name in obj.instance.fields:
                return obj.instance.fields[name]
            found = self._find_method(obj.start_class, name)
            if found is not None:
                closure, defining = found
                return BoundMethod(obj.instance, closure, defining)
            self._error(f"superclass has no attribute '{name}'", node)
        if isinstance(obj, ClassVal):
            found = self._find_method(obj, name)
            if found is not None:
                return found[0]
            self._error(f"class {obj.name} has no attribute '{name}'", node)
        if isinstance(obj, dict):
            if name in obj:
                return obj[name]
            self._error(f"dictionary has no key {stringify(name, nested=True)}", node)
        if isinstance(obj, str):
            if name in STRING_METHODS:
                return BuiltinFunction(
                    name,
                    lambda interp, args, nd, _obj=obj, _name=name: interp._call_string_method(
                        _obj, _name, args, nd
                    ),
                )
            self._error(f"string object has no attribute '{name}'", node)
        if isinstance(obj, list):
            if name in LIST_METHODS:
                return BuiltinFunction(
                    name,
                    lambda interp, args, nd, _obj=obj, _name=name: interp._call_list_method(
                        _obj, _name, args, nd
                    ),
                )
            self._error(f"list object has no attribute '{name}'", node)
        self._error(f"{type_name(obj)} has no attribute '{name}'", node)

    def _member_set(self, obj, name: str, value, node):
        if isinstance(obj, Module):
            obj.attrs[name] = value
            return
        if isinstance(obj, Instance):
            obj.fields[name] = value
            return
        if isinstance(obj, SuperProxy):
            obj.instance.fields[name] = value
            return
        if isinstance(obj, dict):
            obj[name] = value
            return
        self._error(f"{type_name(obj)} does not support attribute assignment", node)

    def _string_method_arg(self, args, node, method):
        self._arity(method, args, 1, 1, node)
        if not isinstance(args[0], str):
            self._error(
                f"{method}() expects a string, got {type_name(args[0])}", node
            )
        return args[0]

    def _call_string_method(self, text: str, method: str, args: list, node):
        if method in ("upper", "lower", "trim", "strip", "title", "capitalize", "reverse"):
            self._arity(method, args, 0, 0, node)
            if method == "upper":
                return text.upper()
            if method == "lower":
                return text.lower()
            if method in ("trim", "strip"):
                return text.strip()
            if method == "title":
                return text.title()
            if method == "capitalize":
                return text.capitalize()
            return text[::-1]
        if method == "split":
            sep = self._string_method_arg(args, node, method)
            if sep == "":
                self._error("split() separator cannot be empty", node)
            return text.split(sep)
        if method == "join":
            self._arity(method, args, 1, 1, node)
            if not isinstance(args[0], list):
                self._error(f"join() expects a list, got {type_name(args[0])}", node)
            return text.join(self._display(item) for item in args[0])
        if method in ("starts_with", "ends_with", "contains"):
            needle = self._string_method_arg(args, node, method)
            if method == "starts_with":
                return text.startswith(needle)
            if method == "ends_with":
                return text.endswith(needle)
            return needle in text
        if method == "replace":
            self._arity(method, args, 2, 2, node)
            old = self._string_method_arg(args[:1], node, method)
            new = self._string_method_arg(args[1:], node, method)
            return text.replace(old, new)
        if method == "find":
            needle = self._string_method_arg(args, node, method)
            return text.find(needle)
        self._error(f"string has no method '{method}'", node)  # unreachable

    def _call_list_method(self, items: list, method: str, args: list, node):
        if method in ("append", "push"):
            self._arity(method, args, 1, 1, node)
            items.append(args[0])
            return items
        if method == "pop":
            self._arity(method, args, 0, 0, node)
            if not items:
                self._error("pop() from an empty list", node)
            return items.pop()
        if method == "map":
            self._arity(method, args, 1, 1, node)
            return [self.call_value(args[0], [item], node) for item in items]
        if method == "filter":
            self._arity(method, args, 1, 1, node)
            return [
                item
                for item in items
                if is_truthy(self.call_value(args[0], [item], node))
            ]
        if method == "reduce":
            self._arity(method, args, 1, 2, node)
            if len(args) == 2:
                acc, rest = args[1], list(items)
            elif items:
                acc, rest = items[0], list(items[1:])
            else:
                self._error("reduce() of an empty list with no initial value", node)
            for item in rest:
                acc = self.call_value(args[0], [acc, item], node)
            return acc
        if method in ("contains", "includes"):
            self._arity(method, args, 1, 1, node)
            return any(values_equal(item, args[0]) for item in items)
        if method == "index":
            self._arity(method, args, 1, 1, node)
            for i, item in enumerate(items):
                if values_equal(item, args[0]):
                    return i
            return -1
        if method == "join":
            self._arity(method, args, 0, 1, node)
            sep = ""
            if args:
                if not isinstance(args[0], str):
                    self._error(
                        f"join() separator must be a string, got {type_name(args[0])}", node
                    )
                sep = args[0]
            return sep.join(self._display(item) for item in items)
        if method == "reverse":
            self._arity(method, args, 0, 0, node)
            return list(reversed(items))
        if method == "sort":
            self._arity(method, args, 0, 0, node)
            if all(is_number(item) for item in items) or all(
                isinstance(item, str) for item in items
            ):
                return sorted(items)
            self._error("sort() requires all numbers or all strings", node)
        self._error(f"list has no method '{method}'", node)  # unreachable

    # -- module loading ---------------------------------------------------------------
    def _builtin_module(self, name: str):
        from .stdlib import make_builtin_module

        return make_builtin_module(name, self)

    def _load_module(self, path: str, node) -> Module:
        builtin_names = {"math", "json", "time", "random", "fs"}
        if (
            "/" not in path
            and "\\" not in path
            and not path.endswith(".zw")
            and path in builtin_names
        ):
            module = self._builtin_module(path)
            if module is not None:
                return module

        base = self._dir_stack[-1] if self._dir_stack else self.source_dir
        raw = Path(path)
        candidates = [raw if raw.is_absolute() else base / raw]
        if raw.suffix != ".zw":
            candidates.append(Path(str(candidates[0]) + ".zw"))
        resolved = None
        for candidate in candidates:
            if candidate.is_file():
                resolved = candidate.resolve()
                break
        if resolved is None:
            self._error(f"cannot find module '{path}' (looked in {base})", node)

        cache_key = str(resolved)
        if cache_key in self._module_cache:
            return self._module_cache[cache_key]

        try:
            source = resolved.read_text(encoding="utf-8")
        except OSError as exc:
            self._error(f"cannot read module '{path}': {exc}", node)
        try:
            program = parse(source)
        except ZwozRuntimeError:
            raise
        except Exception as exc:  # LexError / ParseError from the module file
            from .errors import ZwozError

            if isinstance(exc, ZwozError):
                self._error(f"in module {resolved}: {exc.message}", node)
            raise

        module_env = Environment(parent=self.globals)
        module = Module(resolved.stem, env=module_env)
        self._module_cache[cache_key] = module
        self._dir_stack.append(resolved.parent)
        try:
            self._execute_statements(program.statements, module_env)
        except ZwozRuntimeError:
            self._module_cache.pop(cache_key, None)
            raise
        finally:
            self._dir_stack.pop()
        return module

    # -- calls --------------------------------------------------------------------
    def call_value(self, callee, args: list, node):
        if isinstance(callee, Closure):
            return self._call_closure(callee, args, node)
        if isinstance(callee, BoundMethod):
            return self._call_bound_method(callee, args, node)
        if isinstance(callee, ClassVal):
            return self._call_class(callee, args, node)
        if isinstance(callee, BuiltinFunction):
            try:
                return callee.func(self, args, node)
            except (OverflowError, ZeroDivisionError, ValueError) as exc:
                self._error(str(exc) or "numeric error", node)
        self._error(f"{type_name(callee)} is not callable", node)

    def _find_method(self, klass, name: str):
        """Return (closure, defining_class) for `name` in the class chain, or None."""
        current = klass
        while current is not None:
            if name in current.methods:
                return current.methods[name], current
            current = current.superclass
        return None

    def _is_instance_of(self, value, klass) -> bool:
        if not isinstance(value, Instance):
            return False
        current = value.klass
        while current is not None:
            if current is klass:
                return True
            current = current.superclass
        return False

    def _resolve_class_type(self, expected: str, node, env: Environment) -> ClassVal:
        parts = expected.split(".")
        lookup_env = env if env is not None else self.globals
        try:
            target = lookup_env.get(parts[0], node)
        except ZwozRuntimeError:
            self._error(f"unknown type '{expected}'", node)
        for part in parts[1:]:
            target = self._get_member(target, part, node)
        if not isinstance(target, ClassVal):
            self._error(f"'{expected}' is not a class", node)
        return target

    def _check_type(self, value, expected, node, env: Environment) -> None:
        if expected is None or expected == "any":
            return
        if expected == "int":
            ok = isinstance(value, int) and not isinstance(value, bool)
        elif expected == "float":
            ok = is_number(value)
        elif expected == "string":
            ok = isinstance(value, str)
        elif expected == "bool":
            ok = isinstance(value, bool)
        elif expected == "nil":
            ok = value is None
        elif expected == "list":
            ok = isinstance(value, list)
        elif expected == "dict":
            ok = isinstance(value, dict)
        elif expected == "function":
            ok = isinstance(value, (Closure, BuiltinFunction, BoundMethod, ClassVal))
        else:
            klass = self._resolve_class_type(expected, node, env)
            ok = self._is_instance_of(value, klass)
        if not ok:
            self._error(
                f"type mismatch: expected {expected}, got {type_name(value)}", node
            )

    def _call_closure(
        self, closure: Closure, args: list, node, bound_instance=None, defining_class=None
    ):
        if len(args) != len(closure.params):
            name = closure.name or "anonymous function"
            self._error(
                f"{name} expects {len(closure.params)} argument(s), got {len(args)}",
                node,
            )
        env = Environment(parent=closure.env)
        if bound_instance is not None:
            env.define("self", bound_instance)
            if defining_class is not None:
                env.define(
                    "super", SuperProxy(bound_instance, defining_class.superclass)
                )
        for index, (param, arg) in enumerate(zip(closure.params, args)):
            expected = closure.param_types[index] if index < len(closure.param_types) else None
            self._check_type(arg, expected, node, closure.env)
            env.define(param, arg)
        try:
            for statement in closure.body.statements:
                self.execute_statement(statement, env)
        except _ReturnSignal as signal:
            self._check_type(signal.value, closure.return_type, signal.node, closure.env)
            return signal.value
        except _BreakSignal as signal:
            self._error("'break' outside a loop", signal.node)
        except _ContinueSignal as signal:
            self._error("'continue' outside a loop", signal.node)
        self._check_type(None, closure.return_type, node, closure.env)
        return None

    def _call_bound_method(self, bound: BoundMethod, args: list, node):
        return self._call_closure(
            bound.closure,
            args,
            node,
            bound_instance=bound.instance,
            defining_class=bound.defining_class,
        )

    def _call_class(self, klass: ClassVal, args: list, node):
        instance = Instance(klass)
        found = self._find_method(klass, "init")
        if found is not None:
            closure, defining = found
            self._call_closure(
                closure,
                args,
                node,
                bound_instance=instance,
                defining_class=defining,
            )
        elif args:
            self._error(
                f"{klass.name} constructor expects 0 argument(s), got {len(args)}", node
            )
        return instance

    # -- input ----------------------------------------------------------------------
    def _read_line(self, prompt: str) -> str:
        if self._input_provider is not None:
            line = self._input_provider(prompt)
            if line is None:
                return ""
        else:
            self.output.write(prompt)
            flush = getattr(self.output, "flush", None)
            if flush is not None:
                flush()
            line = sys.stdin.readline()
            if line == "":
                return ""
        if line.endswith("\n"):
            line = line[:-1]
        if line.endswith("\r"):
            line = line[:-1]
        return line

    # -- builtins ---------------------------------------------------------------------
    def _arity(self, name: str, args: list, minimum: int, maximum: int | None, node):
        if maximum is None:
            if len(args) < minimum:
                self._error(
                    f"{name} expects at least {minimum} argument(s), got {len(args)}", node
                )
        elif not (minimum <= len(args) <= maximum):
            expected = str(minimum) if minimum == maximum else f"{minimum}..{maximum}"
            self._error(
                f"{name} expects {expected} argument(s), got {len(args)}", node
            )

    def _make_globals(self) -> Environment:
        env = Environment()

        def builtin(name):
            def decorator(func):
                env.define(name, BuiltinFunction(name, func))
                return func

            return decorator

        @builtin("print")
        def _print(interp, args, node):
            interp.output.write(" ".join(interp._display(arg) for arg in args) + "\n")
            return None

        @builtin("write")
        def _write(interp, args, node):
            interp.output.write(" ".join(interp._display(arg) for arg in args))
            return None

        @builtin("len")
        def _len(interp, args, node):
            interp._arity("len", args, 1, 1, node)
            value = args[0]
            if isinstance(value, (str, list, dict)):
                return len(value)
            interp._error(f"len() does not accept {type_name(value)}", node)

        @builtin("push")
        def _push(interp, args, node):
            interp._arity("push", args, 2, 2, node)
            if not isinstance(args[0], list):
                interp._error(f"push() expects a list, got {type_name(args[0])}", node)
            args[0].append(args[1])
            return args[0]

        @builtin("pop")
        def _pop(interp, args, node):
            interp._arity("pop", args, 1, 1, node)
            if not isinstance(args[0], list):
                interp._error(f"pop() expects a list, got {type_name(args[0])}", node)
            if not args[0]:
                interp._error("pop() from an empty list", node)
            return args[0].pop()

        @builtin("type")
        def _type(interp, args, node):
            interp._arity("type", args, 1, 1, node)
            return type_name(args[0])

        @builtin("str")
        def _str(interp, args, node):
            interp._arity("str", args, 1, 1, node)
            return interp._display(args[0])

        @builtin("int")
        def _int(interp, args, node):
            interp._arity("int", args, 1, 1, node)
            return interp._to_int(args[0], node)

        @builtin("float")
        def _float(interp, args, node):
            interp._arity("float", args, 1, 1, node)
            return interp._to_float(args[0], node)

        @builtin("input")
        def _input(interp, args, node):
            interp._arity("input", args, 0, 1, node)
            prompt = ""
            if args:
                if not isinstance(args[0], str):
                    interp._error(
                        f"input() prompt must be a string, got {type_name(args[0])}", node
                    )
                prompt = args[0]
            return interp._read_line(prompt)

        @builtin("range")
        def _range(interp, args, node):
            interp._arity("range", args, 1, 3, node)
            for arg in args:
                if not isinstance(arg, int) or isinstance(arg, bool):
                    interp._error(f"range() arguments must be ints, got {type_name(arg)}", node)
            if len(args) == 1:
                start, stop, step = 0, args[0], 1
            elif len(args) == 2:
                start, stop, step = args[0], args[1], 1
            else:
                start, stop, step = args
            if step == 0:
                interp._error("range() step cannot be zero", node)
            return list(range(start, stop, step))

        @builtin("abs")
        def _abs(interp, args, node):
            interp._arity("abs", args, 1, 1, node)
            if not is_number(args[0]):
                interp._error(f"abs() expects a number, got {type_name(args[0])}", node)
            return abs(args[0])

        def make_minmax(name, pick_min):
            def _minmax(interp, args, node):
                interp._arity(name, args, 1, None, node)
                values = args
                if len(args) == 1 and isinstance(args[0], list):
                    values = args[0]
                if not values:
                    interp._error(f"{name}() of an empty collection", node)
                best = values[0]
                for value in values[1:]:
                    comparable = (is_number(best) and is_number(value)) or (
                        isinstance(best, str) and isinstance(value, str)
                    )
                    if not comparable:
                        interp._error(
                            f"{name}() cannot compare {type_name(best)} with {type_name(value)}",
                            node,
                        )
                    if (value < best) if pick_min else (value > best):
                        best = value
                return best

            return _minmax

        env.define("min", BuiltinFunction("min", make_minmax("min", True)))
        env.define("max", BuiltinFunction("max", make_minmax("max", False)))

        @builtin("args")
        def _args(interp, args, node):
            interp._arity("args", args, 0, 0, node)
            return list(interp.script_args)

        @builtin("exit")
        def _exit(interp, args, node):
            interp._arity("exit", args, 0, 1, node)
            code = 0
            if args:
                if not isinstance(args[0], int) or isinstance(args[0], bool):
                    interp._error(
                        f"exit() code must be an int, got {type_name(args[0])}", node
                    )
                code = args[0]
            raise ExitSignal(code)

        @builtin("keys")
        def _keys(interp, args, node):
            interp._arity("keys", args, 1, 1, node)
            if not isinstance(args[0], dict):
                interp._error(f"keys() expects a dict, got {type_name(args[0])}", node)
            return list(args[0].keys())

        @builtin("values")
        def _values(interp, args, node):
            interp._arity("values", args, 1, 1, node)
            if not isinstance(args[0], dict):
                interp._error(f"values() expects a dict, got {type_name(args[0])}", node)
            return list(args[0].values())

        @builtin("items")
        def _items(interp, args, node):
            interp._arity("items", args, 1, 1, node)
            if not isinstance(args[0], dict):
                interp._error(f"items() expects a dict, got {type_name(args[0])}", node)
            return [[key, value] for key, value in args[0].items()]

        @builtin("assert")
        def _assert(interp, args, node):
            interp._arity("assert", args, 1, 2, node)
            if not is_truthy(args[0]):
                message = "assertion failed"
                if len(args) > 1:
                    message += ": " + interp._display(args[1])
                interp._error(message, node)
            return None

        return env

    def _to_int(self, value, node) -> int:
        if isinstance(value, bool):
            self._error("cannot convert bool to int", node)
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            if not math.isfinite(value):
                self._error("cannot convert a non-finite float to int", node)
            return int(value)
        if isinstance(value, str):
            try:
                return int(value.strip(), 10)
            except ValueError:
                self._error(f"cannot convert {value!r} to int", node)
        self._error(f"cannot convert {type_name(value)} to int", node)

    def _to_float(self, value, node) -> float:
        if isinstance(value, bool):
            self._error("cannot convert bool to float", node)
        if is_number(value):
            return float(value)
        if isinstance(value, str):
            try:
                result = float(value.strip())
            except ValueError:
                self._error(f"cannot convert {value!r} to float", node)
            if not math.isfinite(result):
                self._error(f"cannot convert {value!r} to float", node)
            return result
        self._error(f"cannot convert {type_name(value)} to float", node)


def interpret(
    source: str,
    output: TextIO | None = None,
    input_provider: Callable[[str], str | None] | None = None,
    script_args: Iterable[str] | None = None,
):
    """Parse and run Zwoz source; returns the last expression value (if any)."""
    interpreter = Interpreter(
        output=output, input_provider=input_provider, script_args=script_args
    )
    return interpreter.execute(parse(source))
