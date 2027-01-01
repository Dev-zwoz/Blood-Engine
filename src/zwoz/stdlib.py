"""Zwoz standard library: builtin modules importable with `import "math";` etc.

Each module is a `Module` whose attributes are `BuiltinFunction` values.
Functions validate their arguments and raise positioned Zwoz runtime errors
via the interpreter's `_error` helper.
"""

from __future__ import annotations

import json as _json
import math as _math
import random as _random
import time as _time
from pathlib import Path

from .errors import ZwozRuntimeError
from .interpreter import BuiltinFunction, Interpreter, Module, type_name


def _fn(name: str, func) -> BuiltinFunction:
    return BuiltinFunction(name, func)


def _check_number(interp, value, node, fname):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        interp._error(f"{fname}() expects a number, got {type_name(value)}", node)
    return value


# -- math ------------------------------------------------------------------------

def _make_math() -> dict:
    consts = {
        "pi": _math.pi,
        "e": _math.e,
        "tau": _math.tau,
        "inf": float("inf"),
    }

    def unary(pyfunc, fname):
        def impl(interp, args, node):
            interp._arity(fname, args, 1, 1, node)
            _check_number(interp, args[0], node, fname)
            try:
                return pyfunc(args[0])
            except (ValueError, OverflowError) as exc:
                interp._error(f"{fname}: {exc}", node)
        return impl

    def binary(pyfunc, fname):
        def impl(interp, args, node):
            interp._arity(fname, args, 2, 2, node)
            _check_number(interp, args[0], node, fname)
            _check_number(interp, args[1], node, fname)
            try:
                return pyfunc(args[0], args[1])
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                interp._error(f"{fname}: {exc}", node)
        return impl

    def sqrt(interp, args, node):
        interp._arity("sqrt", args, 1, 1, node)
        _check_number(interp, args[0], node, "sqrt")
        if args[0] < 0:
            interp._error("sqrt() of a negative number", node)
        return _math.sqrt(args[0])

    def floor(interp, args, node):
        interp._arity("floor", args, 1, 1, node)
        _check_number(interp, args[0], node, "floor")
        return float(_math.floor(args[0]))

    def ceil(interp, args, node):
        interp._arity("ceil", args, 1, 1, node)
        _check_number(interp, args[0], node, "ceil")
        return float(_math.ceil(args[0]))

    def round_(interp, args, node):
        interp._arity("round", args, 1, 2, node)
        _check_number(interp, args[0], node, "round")
        if len(args) == 2:
            _check_number(interp, args[1], node, "round")
            return float(round(args[0], int(args[1])))
        return float(round(args[0]))

    def abs_(interp, args, node):
        interp._arity("abs", args, 1, 1, node)
        _check_number(interp, args[0], node, "abs")
        return abs(args[0])

    def hypot(interp, args, node):
        interp._arity("hypot", args, 2, 2, node)
        _check_number(interp, args[0], node, "hypot")
        _check_number(interp, args[1], node, "hypot")
        return _math.hypot(args[0], args[1])

    return {
        **consts,
        "sqrt": _fn("sqrt", sqrt),
        "pow": _fn("pow", binary(lambda a, b: a ** b, "pow")),
        "abs": _fn("abs", abs_),
        "floor": _fn("floor", floor),
        "ceil": _fn("ceil", ceil),
        "round": _fn("round", round_),
        "sin": _fn("sin", unary(_math.sin, "sin")),
        "cos": _fn("cos", unary(_math.cos, "cos")),
        "tan": _fn("tan", unary(_math.tan, "tan")),
        "asin": _fn("asin", unary(_math.asin, "asin")),
        "acos": _fn("acos", unary(_math.acos, "acos")),
        "atan": _fn("atan", unary(_math.atan, "atan")),
        "atan2": _fn("atan2", binary(_math.atan2, "atan2")),
        "log": _fn("log", unary(_math.log, "log")),
        "log10": _fn("log10", unary(_math.log10, "log10")),
        "exp": _fn("exp", unary(_math.exp, "exp")),
        "hypot": _fn("hypot", hypot),
        "gcd": _fn("gcd", binary(lambda a, b: _math.gcd(int(a), int(b)), "gcd")),
    }


# -- json ------------------------------------------------------------------------

def _zwoz_to_py(value):
    if isinstance(value, dict):
        return {str(key): _zwoz_to_py(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_zwoz_to_py(item) for item in value]
    return value


def _py_to_zwoz(value):
    if isinstance(value, dict):
        return {key: _py_to_zwoz(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_py_to_zwoz(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, (int, float, str)):
        return value
    return str(value)


def _make_json() -> dict:
    def dumps(interp, args, node):
        interp._arity("dumps", args, 1, 1, node)
        try:
            return _json.dumps(_zwoz_to_py(args[0]), ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            interp._error(f"json.dumps: {exc}", node)

    def loads(interp, args, node):
        interp._arity("loads", args, 1, 1, node)
        if not isinstance(args[0], str):
            interp._error(f"loads() expects a string, got {type_name(args[0])}", node)
        try:
            return _py_to_zwoz(_json.loads(args[0]))
        except ValueError as exc:
            interp._error(f"json.loads: {exc}", node)

    return {"dumps": _fn("dumps", dumps), "loads": _fn("loads", loads)}


# -- time ------------------------------------------------------------------------

def _make_time() -> dict:
    def now(interp, args, node):
        interp._arity("now", args, 0, 0, node)
        return _time.time()

    def sleep(interp, args, node):
        interp._arity("sleep", args, 1, 1, node)
        _check_number(interp, args[0], node, "sleep")
        if args[0] < 0:
            interp._error("sleep() seconds cannot be negative", node)
        _time.sleep(float(args[0]))
        return None

    return {"now": _fn("now", now), "sleep": _fn("sleep", sleep)}


# -- random ----------------------------------------------------------------------

def _make_random() -> dict:
    rng = _random.Random()

    def random_(interp, args, node):
        interp._arity("random", args, 0, 0, node)
        return rng.random()

    def randint(interp, args, node):
        interp._arity("randint", args, 2, 2, node)
        _check_number(interp, args[0], node, "randint")
        _check_number(interp, args[1], node, "randint")
        low, high = int(args[0]), int(args[1])
        if high < low:
            interp._error("randint() high must be >= low", node)
        return rng.randint(low, high)

    def randrange(interp, args, node):
        interp._arity("randrange", args, 1, 3, node)
        for arg in args:
            _check_number(interp, arg, node, "randrange")
        try:
            return rng.randrange(*[int(arg) for arg in args])
        except ValueError as exc:
            interp._error(f"randrange: {exc}", node)

    def choice(interp, args, node):
        interp._arity("choice", args, 1, 1, node)
        seq = args[0]
        if isinstance(seq, (list, str)) and len(seq) > 0:
            return rng.choice(seq)
        interp._error("choice() expects a non-empty list or string", node)

    def shuffle(interp, args, node):
        interp._arity("shuffle", args, 1, 1, node)
        if not isinstance(args[0], list):
            interp._error(f"shuffle() expects a list, got {type_name(args[0])}", node)
        rng.shuffle(args[0])
        return args[0]

    def seed(interp, args, node):
        interp._arity("seed", args, 1, 1, node)
        value = args[0]
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            interp._error(f"seed() expects a number or string, got {type_name(value)}", node)
        rng.seed(value)
        return None

    return {
        "random": _fn("random", random_),
        "randint": _fn("randint", randint),
        "randrange": _fn("randrange", randrange),
        "choice": _fn("choice", choice),
        "shuffle": _fn("shuffle", shuffle),
        "seed": _fn("seed", seed),
    }


# -- fs --------------------------------------------------------------------------

def _make_fs(interp: Interpreter) -> dict:
    def _path(interp, value, node, fname):
        if not isinstance(value, str):
            interp._error(f"{fname}() expects a path string, got {type_name(value)}", node)
        path = Path(value)
        if not path.is_absolute():
            path = interp.source_dir / path
        return path

    def read(interp, args, node):
        interp._arity("read", args, 1, 1, node)
        path = _path(interp, args[0], node, "read")
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            interp._error(f"cannot read '{args[0]}': {exc.strerror or exc}", node)

    def write(interp, args, node):
        interp._arity("write", args, 2, 2, node)
        path = _path(interp, args[0], node, "write")
        if not isinstance(args[1], str):
            interp._error(f"write() content must be a string, got {type_name(args[1])}", node)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(args[1], encoding="utf-8")
        except OSError as exc:
            interp._error(f"cannot write '{args[0]}': {exc.strerror or exc}", node)
        return None

    def append(interp, args, node):
        interp._arity("append", args, 2, 2, node)
        path = _path(interp, args[0], node, "append")
        if not isinstance(args[1], str):
            interp._error(f"append() content must be a string, got {type_name(args[1])}", node)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(args[1])
        except OSError as exc:
            interp._error(f"cannot append to '{args[0]}': {exc.strerror or exc}", node)
        return None

    def exists(interp, args, node):
        interp._arity("exists", args, 1, 1, node)
        return _path(interp, args[0], node, "exists").exists()

    def is_dir(interp, args, node):
        interp._arity("is_dir", args, 1, 1, node)
        return _path(interp, args[0], node, "is_dir").is_dir()

    def is_file(interp, args, node):
        interp._arity("is_file", args, 1, 1, node)
        return _path(interp, args[0], node, "is_file").is_file()

    def list_dir(interp, args, node):
        interp._arity("list_dir", args, 1, 1, node)
        path = _path(interp, args[0], node, "list_dir")
        try:
            return sorted(entry.name for entry in path.iterdir())
        except OSError as exc:
            interp._error(f"cannot list '{args[0]}': {exc.strerror or exc}", node)

    def mkdir(interp, args, node):
        interp._arity("mkdir", args, 1, 1, node)
        path = _path(interp, args[0], node, "mkdir")
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            interp._error(f"cannot create directory '{args[0]}': {exc.strerror or exc}", node)
        return None

    def remove(interp, args, node):
        interp._arity("remove", args, 1, 1, node)
        path = _path(interp, args[0], node, "remove")
        try:
            if path.is_dir():
                import shutil

                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as exc:
            interp._error(f"cannot remove '{args[0]}': {exc.strerror or exc}", node)
        return None

    return {
        "read": _fn("read", read),
        "write": _fn("write", write),
        "append": _fn("append", append),
        "exists": _fn("exists", exists),
        "is_dir": _fn("is_dir", is_dir),
        "is_file": _fn("is_file", is_file),
        "list_dir": _fn("list_dir", list_dir),
        "mkdir": _fn("mkdir", mkdir),
        "remove": _fn("remove", remove),
    }


_MAKERS = {
    "math": lambda interp: _make_math(),
    "json": lambda interp: _make_json(),
    "time": lambda interp: _make_time(),
    "random": lambda interp: _make_random(),
    "fs": lambda interp: _make_fs(interp),
}


def make_builtin_module(name: str, interp: Interpreter | None = None) -> Module | None:
    """Build a fresh builtin stdlib module by name (None if unknown)."""
    maker = _MAKERS.get(name)
    if maker is None:
        return None
    return Module(name, attrs=maker(interp))
