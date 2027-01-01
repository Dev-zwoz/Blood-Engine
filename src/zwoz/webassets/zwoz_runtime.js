"use strict";
// Keep in sync with src/zwoz/__init__.py __version__ (asserted by tests).
var __zwozRuntimeVersion = "0.5.1";
/* Zwoz JavaScript runtime.
 *
 * Transpiled Zwoz programs (see src/zwoz/transpiler.py) call these helpers
 * for every operation whose semantics differ from raw JavaScript:
 * truthiness (only false/nil are falsey), type-aware equality, Python-style
 * modulo, dict/list/string behavior, member access, calls, and builtins.
 * Error messages mirror the Python interpreter's wording.
 */

// ---------------------------------------------------------------------------
// Errors and control-flow "exceptions" that are not Zwoz values.

class __ZError extends Error {
    constructor(message, line, col) {
        super(message);
        this.__zwozError = true;
        this.zmessage = message;
        this.zline = line === undefined ? null : line;
        this.zcol = col === undefined ? null : col;
        this.ztype = "ZwozRuntimeError";
    }
    format(path) {
        const loc = this.zline !== null && this.zline !== undefined
            ? `${this.zline}:${this.zcol}: `
            : "";
        const where = path ? `${path}:${loc}` : loc;
        return `${where}${this.ztype}: ${this.zmessage}`;
    }
}

// A Zwoz `throw` of an arbitrary value. Wrapped so user values can never be
// confused with runtime-internal errors.
class __ZThrown {
    constructor(value) { this.value = value; }
}

// `exit(code)` builtin.
class __ZExit {
    constructor(code) { this.code = code; }
}

function __zerr(message, line, col) {
    throw new __ZError(message, line, col);
}

function __zthrowval(value) {
    throw new __ZThrown(value);
}

// Convert anything escaping a Zwoz `catch` binder: thrown values pass
// through; runtime errors become {"message","type","line","col"} dicts.
function __zcaught(e) {
    if (e instanceof __ZThrown) return e.value;
    if (e instanceof __ZError) {
        return __zdict([
            ["message", e.zmessage],
            ["type", e.ztype],
            ["line", e.zline],
            ["col", e.zcol],
        ]);
    }
    throw e; // __ZExit and foreign errors propagate untouched
}

// Top-level runner: swallows exit(), turns uncaught throws into errors.
function __zrunmain(mainFn) {
    try {
        mainFn();
    } catch (e) {
        if (e instanceof __ZExit) return;
        if (e instanceof __ZThrown) {
            __zerr(`uncaught throw: ${__zdisplay(e.value)}`);
        }
        if (e instanceof Error && !e.__zwozError) {
            // e.g. TDZ/ReferenceErrors from transpiled code: report them in
            // Zwoz error shape instead of leaking raw JS errors.
            throw new __ZError(e.message, null, null);
        }
        throw e;
    }
}

// ---------------------------------------------------------------------------
// Core value helpers.

function __ztruthy(v) {
    return v !== false && v !== null && v !== undefined;
}

function __zisnum(v) {
    return typeof v === "number";
}

function __zeq(a, b) {
    if (typeof a === "number" && typeof b === "number") return a === b;
    if (a === null || a === undefined || b === null || b === undefined) {
        return (a === null || a === undefined) && (b === null || b === undefined);
    }
    if (typeof a !== typeof b) return false;
    if (Array.isArray(a) || Array.isArray(b)) {
        if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
        for (let i = 0; i < a.length; i++) if (!__zeq(a[i], b[i])) return false;
        return true;
    }
    if (a instanceof __ZDict || b instanceof __ZDict) {
        if (!(a instanceof __ZDict) || !(b instanceof __ZDict)) return false;
        if (a.map.size !== b.map.size) return false;
        for (const [k, v] of a.map) {
            if (!b.map.has(k) || !__zeq(v, b.map.get(k))) return false;
        }
        return true;
    }
    return a === b; // strings, bools, functions, instances: identity
}

class __ZDict {
    constructor(pairs) {
        this.map = new Map();
        if (pairs) for (const [k, v] of pairs) this.map.set(k, v);
    }
}

function __zcheckkey(key, line, col) {
    const ok = key === null || key === undefined ||
        typeof key === "string" || typeof key === "number" || typeof key === "boolean";
    if (!ok) __zerr(`unhashable dictionary key type: ${__ztypename(key)}`, line, col);
}

function __zdict(pairs, line, col) {
    const d = new __ZDict();
    for (const [k, v] of pairs) {
        __zcheckkey(k, line, col);
        d.map.set(k === undefined ? null : k, v);
    }
    return d;
}

function __zquote(text) {
    const out = text
        .replace(/\\/g, "\\\\")
        .replace(/"/g, '\\"')
        .replace(/\n/g, "\\n")
        .replace(/\t/g, "\\t")
        .replace(/\r/g, "\\r");
    return `"${out}"`;
}

function __znumstr(v) {
    if (Number.isNaN(v)) return "nan";
    if (v === Infinity) return "inf";
    if (v === -Infinity) return "-inf";
    return String(v);
}

function __zisinstance(v) {
    return v !== null && typeof v === "object" && !Array.isArray(v) &&
        !(v instanceof __ZDict) && !v.__zwozModule &&
        v.constructor && v.constructor.__zwozClass === true;
}

function __ztypename(v) {
    if (v === null || v === undefined) return "nil";
    if (typeof v === "boolean") return "bool";
    if (typeof v === "number") return Number.isInteger(v) ? "int" : "float";
    if (typeof v === "string") return "string";
    if (Array.isArray(v)) return "list";
    if (v instanceof __ZDict) return "dict";
    if (v.__zwozModule) return "module";
    if (typeof v === "function") return v.__zwozClass ? "class" : "function";
    if (__zisinstance(v)) return v.constructor.name;
    if (v.__zTypeName) return v.__zTypeName;
    if (v && v.constructor && v.constructor.name && v.constructor.name !== "Object") {
        return v.constructor.name;
    }
    return "object";
}

function __zstringify(v, nested) {
    if (v === null || v === undefined) return "nil";
    if (typeof v === "boolean") return v ? "true" : "false";
    if (typeof v === "number") return __znumstr(v);
    if (typeof v === "string") return nested ? __zquote(v) : v;
    if (Array.isArray(v)) {
        return "[" + v.map((item) => __zstringify(item, true)).join(", ") + "]";
    }
    if (v instanceof __ZDict) {
        const parts = [];
        for (const [k, val] of v.map) {
            parts.push(`${__zstringify(k, true)}: ${__zstringify(val, true)}`);
        }
        return "{" + parts.join(", ") + "}";
    }
    if (v.__zwozModule) return `<module ${v.__zmodName}>`;
    if (typeof v === "function") {
        if (v.__zwozClass) return `<class ${v.name}>`;
        if (v.__zBound) return `<bound method ${v.__zDisplayName || "anonymous"}>`;
        return `<fn ${v.name || "anonymous"}>`;
    }
    if (__zisinstance(v)) return `<${v.constructor.name} instance>`;
    if (v.__zTypeName) return `<${v.__zTypeName}>`;
    return "<object>";
}

// Like the interpreter's _display: honor a `str` method on instances.
function __zdisplay(v) {
    if (v !== null && typeof v === "object" && !Array.isArray(v) && !(v instanceof __ZDict)) {
        const m = __zfindmethod(v, "str");
        if (m) {
            const result = __zcall(m, [], null, null);
            if (typeof result === "string") return result;
            if (result !== v) return __zstringify(result, false);
        }
    }
    return __zstringify(v, false);
}

// Find a method of `name` on v's class chain; returns a bound function or null.
function __zfindmethod(v, name) {
    if (!__zisinstance(v)) return null;
    let proto = v.constructor.prototype;
    while (proto && proto !== Object.prototype) {
        const d = Object.getOwnPropertyDescriptor(proto, name);
        if (d && typeof d.value === "function") return __zbind(d.value, v, name);
        proto = Object.getPrototypeOf(proto);
    }
    return null;
}

function __zbind(fn, thisArg, name) {
    const wrapper = (...args) => fn.apply(thisArg, args);
    wrapper.__zBound = true;
    wrapper.__zDisplayName = name || fn.name || "";
    wrapper.__zArity = fn.__zArity !== undefined ? fn.__zArity : fn.length;
    return wrapper;
}

function __zarity(name, args, minimum, maximum, line, col) {
    if (maximum === null || maximum === undefined) {
        if (args.length < minimum) {
            __zerr(`${name} expects at least ${minimum} argument(s), got ${args.length}`, line, col);
        }
    } else if (!(minimum <= args.length && args.length <= maximum)) {
        const expected = minimum === maximum ? `${minimum}` : `${minimum}..${maximum}`;
        __zerr(`${name} expects ${expected} argument(s), got ${args.length}`, line, col);
    }
}

// ---------------------------------------------------------------------------
// Calls.

function __zcall(callee, args, line, col) {
    if (typeof callee === "function" && callee.__zwozClass) {
        // Constructor call: arity follows the nearest explicit `init`.
        let expected = null;
        let c = callee;
        while (typeof c === "function" && c.__zwozClass) {
            if (c.__zwozCtorExplicit) { expected = c.__zwozCtorArity; break; }
            c = Object.getPrototypeOf(c);
        }
        if (expected === null) {
            if (args.length !== 0) {
                __zerr(`${callee.name} constructor expects 0 argument(s), got ${args.length}`, line, col);
            }
        } else if (args.length !== expected) {
            __zerr(`init expects ${expected} argument(s), got ${args.length}`, line, col);
        }
        try {
            return new callee(...args);
        } catch (e) {
            if (e instanceof __ZError || e instanceof __ZThrown || e instanceof __ZExit) throw e;
            __zerr(e && e.message ? e.message : String(e), line, col);
        }
    }
    if (typeof callee === "function") {
        if (callee.__zBuiltin) {
            try {
                return callee(args, line, col);
            } catch (e) {
                if (e instanceof __ZError || e instanceof __ZThrown || e instanceof __ZExit) throw e;
                __zerr(e && e.message ? e.message : String(e), line, col);
            }
        }
        if (!callee.__zNoArityCheck) {
            const expected = callee.__zArity !== undefined ? callee.__zArity : callee.length;
            if (args.length !== expected) {
                const name = callee.__zDisplayName || callee.name || "anonymous function";
                __zerr(`${name} expects ${expected} argument(s), got ${args.length}`, line, col);
            }
        }
        try {
            return callee(...args);
        } catch (e) {
            if (e instanceof __ZError || e instanceof __ZThrown || e instanceof __ZExit) throw e;
            __zerr(e && e.message ? e.message : String(e), line, col);
        }
    }
    __zerr(`${__ztypename(callee)} is not callable`, line, col);
}

// Call `super.name(...)` from inside a method bound to selfObj.
function __zsupercall(selfObj, name, args, line, col) {
    const ctor = selfObj && selfObj.constructor;
    let proto = ctor ? Object.getPrototypeOf(ctor.prototype) : null;
    while (proto && proto !== Object.prototype) {
        const d = Object.getOwnPropertyDescriptor(proto, name);
        if (d && typeof d.value === "function") {
            return __zcall(__zbind(d.value, selfObj, name), args, line, col);
        }
        if (d && d.get) return __zcall(d.get.call(selfObj), args, line, col);
        proto = Object.getPrototypeOf(proto);
    }
    __zerr(`superclass has no attribute '${name}'`, line, col);
}

function __zsupermember(selfObj, name, line, col) {
    const ctor = selfObj && selfObj.constructor;
    let proto = ctor ? Object.getPrototypeOf(ctor.prototype) : null;
    while (proto && proto !== Object.prototype) {
        const d = Object.getOwnPropertyDescriptor(proto, name);
        if (d) {
            if (d.get) return d.get.call(selfObj);
            if (typeof d.value === "function") return __zbind(d.value, selfObj, name);
            return d.value;
        }
        proto = Object.getPrototypeOf(proto);
    }
    __zerr(`superclass has no attribute '${name}'`, line, col);
}

function __zsupererr(line, col) {
    __zerr("'super' used outside a method", line, col);
}

// ---------------------------------------------------------------------------
// Operators.

function __zbinop(op, a, b, line, col) {
    const ta = () => __ztypename(a);
    const tb = () => __ztypename(b);
    switch (op) {
        case "==": return __zeq(a, b);
        case "!=": return !__zeq(a, b);
        case "<": case "<=": case ">": case ">=": {
            const ok = (__zisnum(a) && __zisnum(b)) ||
                (typeof a === "string" && typeof b === "string");
            if (!ok) __zerr(`cannot compare ${ta()} with ${tb()} using '${op}'`, line, col);
            if (op === "<") return a < b;
            if (op === "<=") return a <= b;
            if (op === ">") return a > b;
            return a >= b;
        }
        case "+":
            if (__zisnum(a) && __zisnum(b)) return a + b;
            if (typeof a === "string" && typeof b === "string") return a + b;
            if (Array.isArray(a) && Array.isArray(b)) return a.concat(b);
            __zerr(`cannot add ${ta()} and ${tb()}`, line, col);
            break;
        case "-":
            if (__zisnum(a) && __zisnum(b)) return a - b;
            __zerr(`cannot subtract ${tb()} from ${ta()}`, line, col);
            break;
        case "*":
            if (__zisnum(a) && __zisnum(b)) return a * b;
            if (typeof a === "string" && __zisnum(b) && Number.isInteger(b)) {
                return b <= 0 ? "" : a.repeat(b);
            }
            if (typeof b === "string" && __zisnum(a) && Number.isInteger(a)) {
                return a <= 0 ? "" : b.repeat(a);
            }
            if (Array.isArray(a) && __zisnum(b) && Number.isInteger(b)) {
                const out = [];
                for (let i = 0; i < b; i++) out.push(...a);
                return out;
            }
            __zerr(`cannot multiply ${ta()} and ${tb()}`, line, col);
            break;
        case "/":
            if (__zisnum(a) && __zisnum(b)) {
                if (b === 0) __zerr("division by zero", line, col);
                return a / b;
            }
            __zerr(`cannot divide ${ta()} by ${tb()}`, line, col);
            break;
        case "%":
            if (__zisnum(a) && __zisnum(b)) {
                if (b === 0) __zerr("division by zero", line, col);
                let r = a % b;
                if (r !== 0 && (r < 0) !== (b < 0)) r += b;
                return r;
            }
            __zerr(`cannot take ${ta()} modulo ${tb()}`, line, col);
            break;
        case "**":
            if (__zisnum(a) && __zisnum(b)) {
                if (a === 0 && b < 0) __zerr(`cannot compute ${__znumstr(a)} ** ${__znumstr(b)}`, line, col);
                const r = a ** b;
                if (Number.isNaN(r)) {
                    // Negative base with fractional exponent etc.
                    __zerr("result is not a real number", line, col);
                }
                if (!Number.isFinite(r) && Number.isFinite(a) && Number.isFinite(b)) {
                    __zerr(`cannot compute ${__znumstr(a)} ** ${__znumstr(b)}`, line, col);
                }
                return r;
            }
            __zerr(`cannot raise ${ta()} to ${tb()}`, line, col);
            break;
        default:
            __zerr(`unknown operator '${op}'`, line, col);
    }
}

function __zneg(v, line, col) {
    if (__zisnum(v)) return -v;
    __zerr(`cannot negate ${__ztypename(v)}`, line, col);
}

// ---------------------------------------------------------------------------
// Indexing.

function __zcheckindex(seqType, length, index, line, col) {
    if (!__zisnum(index) || !Number.isInteger(index)) {
        __zerr(`${seqType} index must be an int, got ${__ztypename(index)}`, line, col);
    }
    let i = index;
    if (i < 0) i += length;
    if (i < 0 || i >= length) {
        __zerr(`${seqType} index out of range: ${index}`, line, col);
    }
    return i;
}

function __zindex(obj, index, line, col) {
    if (Array.isArray(obj)) {
        const i = __zcheckindex("list", obj.length, index, line, col);
        return obj[i];
    }
    if (typeof obj === "string") {
        const chars = Array.from(obj);
        const i = __zcheckindex("string", chars.length, index, line, col);
        return chars[i];
    }
    if (obj instanceof __ZDict) {
        __zcheckkey(index, line, col);
        const key = index === undefined ? null : index;
        if (obj.map.has(key)) return obj.map.get(key);
        __zerr(`dictionary has no key ${__zstringify(index, true)}`, line, col);
    }
    __zerr(`${__ztypename(obj)} is not indexable`, line, col);
}

function __zsetindex(obj, index, value, line, col) {
    if (Array.isArray(obj)) {
        const i = __zcheckindex("list", obj.length, index, line, col);
        obj[i] = value;
        return value;
    }
    if (obj instanceof __ZDict) {
        __zcheckkey(index, line, col);
        obj.map.set(index === undefined ? null : index, value);
        return value;
    }
    __zerr(`${__ztypename(obj)} does not support index assignment`, line, col);
}

function __ziterate(v, line, col) {
    if (Array.isArray(v)) return v.slice();
    if (typeof v === "string") return Array.from(v);
    if (v instanceof __ZDict) return Array.from(v.map.keys());
    __zerr(`${__ztypename(v)} is not iterable (expected list, string, or dict)`, line, col);
}

// ---------------------------------------------------------------------------
// Member access.

const __ZSTRING_METHODS = new Set([
    "upper", "lower", "trim", "strip", "title", "capitalize", "reverse",
    "split", "join", "replace", "starts_with", "ends_with", "contains", "find",
]);
const __ZLIST_METHODS = new Set([
    "append", "push", "pop", "map", "filter", "reduce",
    "contains", "includes", "index", "join", "reverse", "sort",
]);

function __zgetmember(obj, name, line, col) {
    if (obj === null || obj === undefined) {
        __zerr(`nil has no attribute '${name}'`, line, col);
    }
    if (typeof obj === "string") {
        if (__ZSTRING_METHODS.has(name)) {
            return __zbuiltin((args, l2, c2) => __zcallStringMethod(obj, name, args, l2, c2), name);
        }
        __zerr(`string object has no attribute '${name}'`, line, col);
    }
    if (Array.isArray(obj)) {
        if (__ZLIST_METHODS.has(name)) {
            return __zbuiltin((args, l2, c2) => __zcallListMethod(obj, name, args, l2, c2), name);
        }
        __zerr(`list object has no attribute '${name}'`, line, col);
    }
    if (obj instanceof __ZDict) {
        if (obj.map.has(name)) return obj.map.get(name);
        __zerr(`dictionary has no key ${__zquote(name)}`, line, col);
    }
    if (typeof obj === "function") {
        if (obj.__zwozClass) {
            let proto = obj.prototype;
            while (proto && proto !== Object.prototype) {
                const d = Object.getOwnPropertyDescriptor(proto, name);
                if (d && typeof d.value === "function") return d.value;
                proto = Object.getPrototypeOf(proto);
            }
            __zerr(`class ${obj.name} has no attribute '${name}'`, line, col);
        }
        __zerr(`function has no attribute '${name}'`, line, col);
    }
    if (typeof obj === "object") {
        if (obj.__zwozModule) {
            if (name in obj) return obj[name];
            __zerr(`module '${obj.__zmodName}' has no attribute '${name}'`, line, col);
        }
        if (Object.prototype.hasOwnProperty.call(obj, name)) return obj[name];
        let proto = Object.getPrototypeOf(obj);
        while (proto && proto !== Object.prototype) {
            const d = Object.getOwnPropertyDescriptor(proto, name);
            if (d) {
                if (d.get) return d.get.call(obj);
                if (typeof d.value === "function") return __zbind(d.value, obj, name);
                return d.value;
            }
            proto = Object.getPrototypeOf(proto);
        }
        __zerr(`${__ztypename(obj)} object has no attribute '${name}'`, line, col);
    }
    __zerr(`${__ztypename(obj)} has no attribute '${name}'`, line, col);
}

function __zsetmember(obj, name, value, line, col) {
    if (obj !== null && typeof obj === "object") {
        if (obj instanceof __ZDict) {
            obj.map.set(name, value);
            return value;
        }
        if (Array.isArray(obj)) {
            __zerr("list does not support attribute assignment", line, col);
        }
        obj[name] = value; // invokes setters (e.g. game objects) if present
        return value;
    }
    __zerr(`${__ztypename(obj)} does not support attribute assignment`, line, col);
}

// Mark a plain JS function as a Zwoz builtin (no fixed-arity check in __zcall;
// builtins validate arity themselves via __zarity; __zcall passes (args, line, col)).
function __zbuiltin(fn, name) {
    const wrapper = (args, line, col) => fn(args, line, col);
    wrapper.__zBuiltin = true;
    wrapper.__zNoArityCheck = true;
    wrapper.__zDisplayName = name || fn.name || "";
    return wrapper;
}


function __zstrArg(args, name, line, col) {
    __zarity(name, args, 1, 1, line, col);
    if (typeof args[0] !== "string") {
        __zerr(`${name}() expects a string, got ${__ztypename(args[0])}`, line, col);
    }
    return args[0];
}

function __zcallStringMethod(text, method, args, line, col) {
    switch (method) {
        case "upper": __zarity(method, args, 0, 0, line, col); return text.toUpperCase();
        case "lower": __zarity(method, args, 0, 0, line, col); return text.toLowerCase();
        case "trim": case "strip": __zarity(method, args, 0, 0, line, col); return text.trim();
        case "title": {
            __zarity(method, args, 0, 0, line, col);
            return text.replace(/(^|[^A-Za-z])([A-Za-z]+)/g,
                (m, pre, word) => pre + word.charAt(0).toUpperCase() + word.slice(1).toLowerCase());
        }
        case "capitalize": {
            __zarity(method, args, 0, 0, line, col);
            if (text.length === 0) return text;
            return text.charAt(0).toUpperCase() + text.slice(1).toLowerCase();
        }
        case "reverse": {
            __zarity(method, args, 0, 0, line, col);
            return Array.from(text).reverse().join("");
        }
        case "split": {
            const sep = __zstrArg(args, method, line, col);
            if (sep === "") __zerr("split() separator cannot be empty", line, col);
            return text.split(sep);
        }
        case "join": {
            __zarity(method, args, 1, 1, line, col);
            if (!Array.isArray(args[0])) {
                __zerr(`join() expects a list, got ${__ztypename(args[0])}`, line, col);
            }
            return args[0].map((x) => __zdisplay(x)).join(text);
        }
        case "starts_with": return text.startsWith(__zstrArg(args, method, line, col));
        case "ends_with": return text.endsWith(__zstrArg(args, method, line, col));
        case "contains": return text.includes(__zstrArg(args, method, line, col));
        case "replace": {
            __zarity(method, args, 2, 2, line, col);
            const from = __zstrArg(args.slice(0, 1), method, line, col);
            const to = __zstrArg(args.slice(1), method, line, col);
            return text.split(from).join(to);
        }
        case "find": return text.indexOf(__zstrArg(args, method, line, col));
        default: __zerr(`string has no method '${method}'`, line, col);
    }
}

function __zcallListMethod(items, method, args, line, col) {
    switch (method) {
        case "append": case "push":
            __zarity(method, args, 1, 1, line, col);
            items.push(args[0]);
            return items;
        case "pop":
            __zarity(method, args, 0, 0, line, col);
            if (items.length === 0) __zerr("pop() from an empty list", line, col);
            return items.pop();
        case "map":
            __zarity(method, args, 1, 1, line, col);
            return items.map((x) => __zcall(args[0], [x], line, col));
        case "filter":
            __zarity(method, args, 1, 1, line, col);
            return items.filter((x) => __ztruthy(__zcall(args[0], [x], line, col)));
        case "reduce": {
            __zarity(method, args, 1, 2, line, col);
            let acc, rest;
            if (args.length === 2) { acc = args[1]; rest = items.slice(); }
            else if (items.length > 0) { acc = items[0]; rest = items.slice(1); }
            else __zerr("reduce() of an empty list with no initial value", line, col);
            for (const x of rest) acc = __zcall(args[0], [acc, x], line, col);
            return acc;
        }
        case "contains": case "includes":
            __zarity(method, args, 1, 1, line, col);
            return items.some((x) => __zeq(x, args[0]));
        case "index": {
            __zarity(method, args, 1, 1, line, col);
            for (let i = 0; i < items.length; i++) if (__zeq(items[i], args[0])) return i;
            return -1;
        }
        case "join": {
            __zarity(method, args, 0, 1, line, col);
            let sep = "";
            if (args.length === 1) {
                if (typeof args[0] !== "string") {
                    __zerr(`join() separator must be a string, got ${__ztypename(args[0])}`, line, col);
                }
                sep = args[0];
            }
            return items.map((x) => __zdisplay(x)).join(sep);
        }
        case "reverse":
            __zarity(method, args, 0, 0, line, col);
            return items.slice().reverse();
        case "sort": {
            __zarity(method, args, 0, 0, line, col);
            if (items.every((x) => __zisnum(x)) || items.every((x) => typeof x === "string")) {
                return items.slice().sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
            }
            __zerr("sort() requires all numbers or all strings", line, col);
        }
        default: __zerr(`list has no method '${method}'`, line, col);
    }
}

// ---------------------------------------------------------------------------
// Builtins available to every Zwoz program.

function __zprintLine(text, newline) {
    const s = newline ? text + "\n" : text;
    if (typeof window !== "undefined" && typeof window.__zPrintSink === "function") {
        window.__zPrintSink(s);
    } else if (typeof globalThis !== "undefined" && typeof globalThis.__zPrintSink === "function") {
        globalThis.__zPrintSink(s);
    } else {
        // Browsers have console; so does Node.
        if (newline) console.log(text); else console.log(text);
    }
}

function __zreadLine(prompt) {
    if (typeof window !== "undefined" && window.prompt) {
        const r = window.prompt(prompt || "");
        return r === null ? "" : r;
    }
    if (typeof require === "function") {
        try {
            const fs = require("fs");
            const buf = fs.readFileSync(0, "utf8");
            const line = buf.split("\n")[0];
            return line.endsWith("\r") ? line.slice(0, -1) : line;
        } catch (e) { return ""; }
    }
    return "";
}

function __zmknumcheck(name, args, line, col) {
    __zarity(name, args, 1, 1, line, col);
    if (!__zisnum(args[0])) {
        __zerr(`${name}() expects a number, got ${__ztypename(args[0])}`, line, col);
    }
    return args[0];
}

const __ZBUILTINS = {
    print: __zbuiltin((args, l, c) => {
        __zprintLine(args.map((a) => __zdisplay(a)).join(" "), true);
        return null;
    }, "print"),
    write: __zbuiltin((args, l, c) => {
        __zprintLine(args.map((a) => __zdisplay(a)).join(" "), false);
        return null;
    }, "write"),
    len: __zbuiltin((args, l, c) => {
        __zarity("len", args, 1, 1, l, c);
        const v = args[0];
        if (typeof v === "string") return Array.from(v).length;
        if (Array.isArray(v)) return v.length;
        if (v instanceof __ZDict) return v.map.size;
        __zerr(`len() does not accept ${__ztypename(v)}`, l, c);
    }, "len"),
    push: __zbuiltin((args, l, c) => {
        __zarity("push", args, 2, 2, l, c);
        if (!Array.isArray(args[0])) {
            __zerr(`push() expects a list, got ${__ztypename(args[0])}`, l, c);
        }
        args[0].push(args[1]);
        return args[0];
    }, "push"),
    pop: __zbuiltin((args, l, c) => {
        __zarity("pop", args, 1, 1, l, c);
        if (!Array.isArray(args[0])) {
            __zerr(`pop() expects a list, got ${__ztypename(args[0])}`, l, c);
        }
        if (args[0].length === 0) __zerr("pop() from an empty list", l, c);
        return args[0].pop();
    }, "pop"),
    type: __zbuiltin((args, l, c) => {
        __zarity("type", args, 1, 1, l, c);
        return __ztypename(args[0]);
    }, "type"),
    str: __zbuiltin((args, l, c) => {
        __zarity("str", args, 1, 1, l, c);
        return __zdisplay(args[0]);
    }, "str"),
    int: __zbuiltin((args, l, c) => {
        __zarity("int", args, 1, 1, l, c);
        const v = args[0];
        if (typeof v === "boolean") __zerr("cannot convert bool to int", l, c);
        if (__zisnum(v)) {
            if (!Number.isFinite(v)) __zerr("cannot convert a non-finite float to int", l, c);
            return Math.trunc(v);
        }
        if (typeof v === "string") {
            const t = v.trim();
            if (/^[+-]?\d+$/.test(t)) return parseInt(t, 10);
            __zerr(`cannot convert ${__zquote(v)} to int`, l, c);
        }
        __zerr(`cannot convert ${__ztypename(v)} to int`, l, c);
    }, "int"),
    float: __zbuiltin((args, l, c) => {
        __zarity("float", args, 1, 1, l, c);
        const v = args[0];
        if (typeof v === "boolean") __zerr("cannot convert bool to float", l, c);
        if (__zisnum(v)) return v;
        if (typeof v === "string") {
            const t = v.trim();
            const r = Number(t);
            if (t === "" || Number.isNaN(r) || !Number.isFinite(r)) {
                __zerr(`cannot convert ${__zquote(v)} to float`, l, c);
            }
            return r;
        }
        __zerr(`cannot convert ${__ztypename(v)} to float`, l, c);
    }, "float"),
    input: __zbuiltin((args, l, c) => {
        __zarity("input", args, 0, 1, l, c);
        let promptText = "";
        if (args.length === 1) {
            if (typeof args[0] !== "string") {
                __zerr(`input() prompt must be a string, got ${__ztypename(args[0])}`, l, c);
            }
            promptText = args[0];
        }
        return __zreadLine(promptText);
    }, "input"),
    range: __zbuiltin((args, l, c) => {
        __zarity("range", args, 1, 3, l, c);
        for (const a of args) {
            if (!__zisnum(a) || !Number.isInteger(a)) {
                __zerr(`range() arguments must be ints, got ${__ztypename(a)}`, l, c);
            }
        }
        let start, stop, step;
        if (args.length === 1) { start = 0; stop = args[0]; step = 1; }
        else if (args.length === 2) { start = args[0]; stop = args[1]; step = 1; }
        else { [start, stop, step] = args; }
        if (step === 0) __zerr("range() step cannot be zero", l, c);
        const out = [];
        if (step > 0) for (let i = start; i < stop; i += step) out.push(i);
        else for (let i = start; i > stop; i += step) out.push(i);
        if (out.length > 10000000) __zerr("range() result is too large", l, c);
        return out;
    }, "range"),
    abs: __zbuiltin((args, l, c) => Math.abs(__zmknumcheck("abs", args, l, c)), "abs"),
    min: __zbuiltin((args, l, c) => __zminmax("min", args, true, l, c), "min"),
    max: __zbuiltin((args, l, c) => __zminmax("max", args, false, l, c), "max"),
    keys: __zbuiltin((args, l, c) => {
        __zarity("keys", args, 1, 1, l, c);
        if (!(args[0] instanceof __ZDict)) {
            __zerr(`keys() expects a dict, got ${__ztypename(args[0])}`, l, c);
        }
        return Array.from(args[0].map.keys());
    }, "keys"),
    values: __zbuiltin((args, l, c) => {
        __zarity("values", args, 1, 1, l, c);
        if (!(args[0] instanceof __ZDict)) {
            __zerr(`values() expects a dict, got ${__ztypename(args[0])}`, l, c);
        }
        return Array.from(args[0].map.values());
    }, "values"),
    items: __zbuiltin((args, l, c) => {
        __zarity("items", args, 1, 1, l, c);
        if (!(args[0] instanceof __ZDict)) {
            __zerr(`items() expects a dict, got ${__ztypename(args[0])}`, l, c);
        }
        return Array.from(args[0].map.entries()).map(([k, v]) => [k, v]);
    }, "items"),
    assert: __zbuiltin((args, l, c) => {
        __zarity("assert", args, 1, 2, l, c);
        if (!__ztruthy(args[0])) {
            let msg = "assertion failed";
            if (args.length > 1) msg += ": " + __zdisplay(args[1]);
            __zerr(msg, l, c);
        }
        return null;
    }, "assert"),
    args: __zbuiltin((args, l, c) => {
        __zarity("args", args, 0, 0, l, c);
        const src = (typeof window !== "undefined" && window.__zwozArgs) ||
            globalThis.__zwozArgs || [];
        return src.slice();
    }, "args"),
    exit: __zbuiltin((args, l, c) => {
        __zarity("exit", args, 0, 1, l, c);
        let code = 0;
        if (args.length === 1) {
            if (!__zisnum(args[0]) || !Number.isInteger(args[0])) {
                __zerr(`exit() expects an int code, got ${__ztypename(args[0])}`, l, c);
            }
            code = args[0];
        }
        throw new __ZExit(code);
    }, "exit"),
};

function __zminmax(name, args, pickMin, line, col) {
    __zarity(name, args, 1, null, line, col);
    let values = args;
    if (args.length === 1 && Array.isArray(args[0])) values = args[0];
    if (values.length === 0) __zerr(`${name}() of an empty collection`, line, col);
    let best = values[0];
    for (let i = 1; i < values.length; i++) {
        const v = values[i];
        const comparable = (__zisnum(best) && __zisnum(v)) ||
            (typeof best === "string" && typeof v === "string");
        if (!comparable) {
            __zerr(`${name}() cannot compare ${__ztypename(best)} with ${__ztypename(v)}`, line, col);
        }
        if (pickMin ? v < best : v > best) best = v;
    }
    return best;
}

// ---------------------------------------------------------------------------
// Builtin modules (math/json/time/random/game3d). `fs` is unavailable here.

function __zmodule(name, attrs) {
    const m = Object.assign({}, attrs);
    m.__zwozModule = true;
    m.__zmodName = name;
    return m;
}

function __zimport(name, line, col) {
    switch (name) {
        case "math": return __zmathModule();
        case "json": return __zjsonModule();
        case "time": return __ztimeModule();
        case "random": return __zrandomModule();
        case "game3d": {
            const g = (typeof window !== "undefined" && window.__zwozGame3D) ||
                globalThis.__zwozGame3D;
            if (!g) __zerr("game3d module is not loaded (include zwoz3d.js)", line, col);
            return g;
        }
        case "fs":
            __zerr("fs module is not available in the web build", line, col);
            break;
        default:
            __zerr(`cannot find module '${name}'`, line, col);
    }
}

function __zmathModule() {
    const one = (fname, f) => __zbuiltin((args, l, c) => {
        const v = __zmknumcheck(fname, args, l, c);
        try { return f(v); } catch (e) { __zerr(`${fname}: ${e.message}`, l, c); }
    }, fname);
    const two = (fname, f) => __zbuiltin((args, l, c) => {
        __zarity(fname, args, 2, 2, l, c);
        for (const a of args) {
            if (!__zisnum(a)) __zerr(`${fname}() expects a number, got ${__ztypename(a)}`, l, c);
        }
        try { return f(args[0], args[1]); } catch (e) { __zerr(`${fname}: ${e.message}`, l, c); }
    }, fname);
    return __zmodule("math", {
        pi: Math.PI, e: Math.E, tau: Math.PI * 2, inf: Infinity,
        sqrt: __zbuiltin((args, l, c) => {
            const v = __zmknumcheck("sqrt", args, l, c);
            if (v < 0) __zerr("sqrt() of a negative number", l, c);
            return Math.sqrt(v);
        }, "sqrt"),
        pow: two("pow", (a, b) => a ** b),
        abs: one("abs", Math.abs),
        floor: one("floor", Math.floor),
        ceil: one("ceil", Math.ceil),
        round: __zbuiltin((args, l, c) => {
            __zarity("round", args, 1, 2, l, c);
            if (!__zisnum(args[0])) __zerr(`round() expects a number, got ${__ztypename(args[0])}`, l, c);
            if (args.length === 2) {
                if (!__zisnum(args[1])) __zerr(`round() expects a number, got ${__ztypename(args[1])}`, l, c);
                const f = 10 ** args[1];
                return Math.round(args[0] * f) / f;
            }
            return Math.round(args[0]);
        }, "round"),
        sin: one("sin", Math.sin), cos: one("cos", Math.cos), tan: one("tan", Math.tan),
        asin: one("asin", Math.asin), acos: one("acos", Math.acos), atan: one("atan", Math.atan),
        atan2: two("atan2", Math.atan2),
        log: one("log", (x) => { if (x <= 0) throw new Error("math domain error"); return Math.log(x); }),
        log10: one("log10", (x) => { if (x <= 0) throw new Error("math domain error"); return Math.log10(x); }),
        exp: one("exp", Math.exp),
        hypot: two("hypot", Math.hypot),
        gcd: two("gcd", (a, b) => {
            a = Math.abs(Math.trunc(a)); b = Math.abs(Math.trunc(b));
            while (b !== 0) { const t = a % b; a = b; b = t; }
            return a;
        }),
    });
}

function __zpyToStr(k) {
    if (k === true) return "True";
    if (k === false) return "False";
    if (k === null || k === undefined) return "None";
    return String(k);
}

function __ztoPlain(v) {
    if (v instanceof __ZDict) {
        const o = {};
        for (const [k, val] of v.map) o[__zpyToStr(k)] = __ztoPlain(val);
        return o;
    }
    if (Array.isArray(v)) return v.map(__ztoPlain);
    if (v === undefined) return null;
    return v;
}

function __zfromPlain(v) {
    if (Array.isArray(v)) return v.map(__zfromPlain);
    if (v !== null && typeof v === "object") {
        const d = new __ZDict();
        for (const k of Object.keys(v)) d.map.set(k, __zfromPlain(v[k]));
        return d;
    }
    return v;
}

function __zjsonModule() {
    return __zmodule("json", {
        dumps: __zbuiltin((args, l, c) => {
            __zarity("dumps", args, 1, 1, l, c);
            try { return JSON.stringify(__ztoPlain(args[0])); }
            catch (e) { __zerr(`json.dumps: ${e.message}`, l, c); }
        }, "dumps"),
        loads: __zbuiltin((args, l, c) => {
            __zarity("loads", args, 1, 1, l, c);
            if (typeof args[0] !== "string") {
                __zerr(`loads() expects a string, got ${__ztypename(args[0])}`, l, c);
            }
            try { return __zfromPlain(JSON.parse(args[0])); }
            catch (e) { __zerr(`json.loads: ${e.message}`, l, c); }
        }, "loads"),
    });
}

function __ztimeModule() {
    return __zmodule("time", {
        now: __zbuiltin((args, l, c) => {
            __zarity("now", args, 0, 0, l, c);
            return Date.now() / 1000;
        }, "now"),
        sleep: __zbuiltin((args, l, c) => {
            __zarity("sleep", args, 1, 1, l, c);
            const v = __zmknumcheck("sleep", args, l, c);
            if (v < 0) __zerr("sleep() seconds cannot be negative", l, c);
            if (typeof window !== "undefined") {
                __zerr("sleep() is not available in the browser build", l, c);
            }
            const ms = Math.round(v * 1000);
            try {
                Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
            } catch (e) { /* main thread without SAB: give up silently */ }
            return null;
        }, "sleep"),
    });
}

function __zmulberry32(seed) {
    let a = seed >>> 0;
    return function () {
        a |= 0; a = (a + 0x6D2B79F5) | 0;
        let t = Math.imul(a ^ (a >>> 15), 1 | a);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

function __zrandomModule() {
    let rng = __zmulberry32((Math.random() * 4294967296) >>> 0);
    const num = (fname, args, l, c) => {
        if (!__zisnum(args[0])) __zerr(`${fname}() expects a number, got ${__ztypename(args[0])}`, l, c);
        return args[0];
    };
    return __zmodule("random", {
        random: __zbuiltin((args, l, c) => { __zarity("random", args, 0, 0, l, c); return rng(); }, "random"),
        randint: __zbuiltin((args, l, c) => {
            __zarity("randint", args, 2, 2, l, c);
            const lo = Math.trunc(num("randint", args, l, c));
            const hi = Math.trunc(num("randint", args.slice(1), l, c));
            if (hi < lo) __zerr("randint() high must be >= low", l, c);
            return lo + Math.floor(rng() * (hi - lo + 1));
        }, "randint"),
        randrange: __zbuiltin((args, l, c) => {
            __zarity("randrange", args, 1, 3, l, c);
            for (const a of args) num("randrange", [a], l, c);
            let start = 0, stop, step = 1;
            if (args.length === 1) stop = Math.trunc(args[0]);
            else if (args.length === 2) { start = Math.trunc(args[0]); stop = Math.trunc(args[1]); }
            else { start = Math.trunc(args[0]); stop = Math.trunc(args[1]); step = Math.trunc(args[2]); }
            if (step === 0) __zerr("randrange: zero step", l, c);
            const n = Math.ceil((stop - start) / step);
            if (n <= 0) __zerr("randrange: empty range", l, c);
            return start + step * Math.floor(rng() * n);
        }, "randrange"),
        choice: __zbuiltin((args, l, c) => {
            __zarity("choice", args, 1, 1, l, c);
            const seq = args[0];
            if ((Array.isArray(seq) || typeof seq === "string") && seq.length > 0) {
                const arr = typeof seq === "string" ? Array.from(seq) : seq;
                return arr[Math.floor(rng() * arr.length)];
            }
            __zerr("choice() expects a non-empty list or string", l, c);
        }, "choice"),
        shuffle: __zbuiltin((args, l, c) => {
            __zarity("shuffle", args, 1, 1, l, c);
            if (!Array.isArray(args[0])) {
                __zerr(`shuffle() expects a list, got ${__ztypename(args[0])}`, l, c);
            }
            const arr = args[0];
            for (let i = arr.length - 1; i > 0; i--) {
                const j = Math.floor(rng() * (i + 1));
                [arr[i], arr[j]] = [arr[j], arr[i]];
            }
            return arr;
        }, "shuffle"),
        seed: __zbuiltin((args, l, c) => {
            __zarity("seed", args, 1, 1, l, c);
            const v = args[0];
            if (typeof v === "boolean" || (typeof v !== "number" && typeof v !== "string")) {
                __zerr(`seed() expects a number or string, got ${__ztypename(v)}`, l, c);
            }
            let h = 2166136261 >>> 0;
            const s = String(v);
            for (let i = 0; i < s.length; i++) {
                h ^= s.charCodeAt(i);
                h = Math.imul(h, 16777619);
            }
            rng = __zmulberry32((typeof v === "number" ? Math.trunc(v) : 0) ^ h || h);
            return null;
        }, "seed"),
    });
}
