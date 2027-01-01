"""Tree-walking interpreter for Zwoz.

Values map onto Python values: int, float, str, bool, None (nil), list, dict,
plus Closure/BuiltinFunction objects. Only `false` and `nil` are falsey.
"""

from __future__ import annotations

import math
import sys
from typing import Callable, Iterable, TextIO

from . import nodes
from .errors import ZwozRuntimeError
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
    if isinstance(value, (Closure, BuiltinFunction)):
        return "function"
    return type(value).__name__


def values_equal(a, b) -> bool:
    """Deep, type-aware equality (`1 == true` is false, `1 == 1.0` is true)."""
    if isinstance(a, (Closure, BuiltinFunction)) or isinstance(b, (Closure, BuiltinFunction)):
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
        self.parent = parent

    def define(self, name: str, value) -> None:
        self.vars[name] = value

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
                env.vars[name] = value
                return
            env = env.parent
        raise ZwozRuntimeError(
            f"undefined variable '{name}'",
            getattr(node, "line", None),
            getattr(node, "col", None),
        )


class Closure:
    def __init__(self, name, params, body, env: Environment):
        self.name = name  # str | None
        self.params = params  # list[str]
        self.body = body  # Block node
        self.env = env  # defining environment (captured)


class BuiltinFunction:
    # func signature: (interpreter, args: list, node) -> value
    def __init__(self, name: str, func: Callable):
        self.name = name
        self.func = func


# -- interpreter ------------------------------------------------------------------

_COMPOUND_OPS = {"+=": "+", "-=": "-", "*=": "*", "/=": "/", "%=": "%"}


class Interpreter:
    def __init__(
        self,
        output: TextIO | None = None,
        input_provider: Callable[[str], str | None] | None = None,
        script_args: Iterable[str] | None = None,
    ):
        self.output: TextIO = output if output is not None else sys.stdout
        self._input_provider = input_provider
        self.script_args = list(script_args) if script_args is not None else []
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

    # -- entry points -----------------------------------------------------------
    def execute(self, program: nodes.Program):
        """Run a whole program in the global scope; returns the last expression value."""
        try:
            result = None
            for statement in program.statements:
                result = self.execute_statement(statement, self.globals)
            return result
        except _ReturnSignal as signal:
            self._error("'return' outside a function", signal.node)
        except _BreakSignal as signal:
            self._error("'break' outside a loop", signal.node)
        except _ContinueSignal as signal:
            self._error("'continue' outside a loop", signal.node)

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
        env.define(stmt.name, Closure(stmt.name, stmt.params, stmt.body, env))
        return None

    def _exec_return(self, stmt: nodes.Return, env: Environment):
        value = self._eval(stmt.value, env) if stmt.value is not None else None
        raise _ReturnSignal(value, stmt)

    def _exec_break(self, stmt: nodes.Break, env: Environment):
        raise _BreakSignal(stmt)

    def _exec_continue(self, stmt: nodes.Continue, env: Environment):
        raise _ContinueSignal(stmt)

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
        return Closure(None, node.params, node.body, env)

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

    # -- calls --------------------------------------------------------------------
    def call_value(self, callee, args: list, node):
        if isinstance(callee, Closure):
            return self._call_closure(callee, args, node)
        if isinstance(callee, BuiltinFunction):
            try:
                return callee.func(self, args, node)
            except (OverflowError, ZeroDivisionError, ValueError) as exc:
                self._error(str(exc) or "numeric error", node)
        self._error(f"{type_name(callee)} is not callable", node)

    def _call_closure(self, closure: Closure, args: list, node):
        if len(args) != len(closure.params):
            name = closure.name or "anonymous function"
            self._error(
                f"{name} expects {len(closure.params)} argument(s), got {len(args)}",
                node,
            )
        env = Environment(parent=closure.env)
        for param, arg in zip(closure.params, args):
            env.define(param, arg)
        try:
            for statement in closure.body.statements:
                self.execute_statement(statement, env)
        except _ReturnSignal as signal:
            return signal.value
        except _BreakSignal as signal:
            self._error("'break' outside a loop", signal.node)
        except _ContinueSignal as signal:
            self._error("'continue' outside a loop", signal.node)
        return None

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
            interp.output.write(" ".join(stringify(arg) for arg in args) + "\n")
            return None

        @builtin("write")
        def _write(interp, args, node):
            interp.output.write(" ".join(stringify(arg) for arg in args))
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
            return stringify(args[0])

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
