"""Recursive-descent parser for Zwoz: tokens in, AST out.

Grammar (see docs/grammar.md for the full EBNF):

    program    -> statement* EOF
    statement  -> let | fn-decl | if | while | for | return | break
                  | continue | block | assign | expression ";"
    expression -> or
    or         -> and ("||" and)*
    and        -> equality ("&&" equality)*
    equality   -> comparison (("==" | "!=") comparison)*
    comparison -> term (("<" | "<=" | ">" | ">=") term)*
    term       -> factor (("+" | "-") factor)*
    factor     -> unary (("*" | "/" | "%") unary)*
    unary      -> ("!" | "-") unary | power
    power      -> postfix ("**" unary)?
    postfix    -> primary ("(" args ")" | "[" expression "]")*
    primary    -> literal | ident | "(" expression ")" | list | dict | fn-expr
"""

from __future__ import annotations

from . import nodes
from .errors import LexError, ParseError
from .lexer import Token, TokenType, tokenize

import dataclasses


def _describe(token: Token) -> str:
    if token.type is TokenType.EOF:
        return "end of input"
    if token.type is TokenType.STRING:
        return "a string"
    if token.value is not None:
        return repr(token.value)
    return token.type.name


_ASSIGN_OPS = {
    TokenType.ASSIGN: "=",
    TokenType.PLUS_ASSIGN: "+=",
    TokenType.MINUS_ASSIGN: "-=",
    TokenType.STAR_ASSIGN: "*=",
    TokenType.SLASH_ASSIGN: "/=",
    TokenType.PERCENT_ASSIGN: "%=",
}


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    # -- token helpers ------------------------------------------------------
    @property
    def current(self) -> Token:
        return self.tokens[self.pos]

    def _peek(self, offset: int = 1) -> Token:
        idx = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[idx]

    def _advance(self) -> Token:
        token = self.current
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return token

    def _check(self, *types: TokenType) -> bool:
        return self.current.type in types

    def _match(self, *types: TokenType) -> Token | None:
        if self._check(*types):
            return self._advance()
        return None

    def _error(self, message: str, token: Token | None = None):
        token = token or self.current
        raise ParseError(
            message,
            token.line,
            token.col,
            at_eof=token.type is TokenType.EOF,
        )

    def _expect(self, token_type: TokenType, message: str) -> Token:
        if self._check(token_type):
            return self._advance()
        self._error(f"{message}; found {_describe(self.current)}")
        raise AssertionError("unreachable")  # for type checkers

    def _at_node(self, token: Token) -> dict:
        return {"line": token.line, "col": token.col}

    def _optional_semicolon(self) -> None:
        self._match(TokenType.SEMICOLON)

    # -- entry point --------------------------------------------------------
    def parse_program(self) -> nodes.Program:
        statements = []
        while not self._check(TokenType.EOF):
            statements.append(self._statement())
        first = statements[0] if statements else None
        return nodes.Program(
            statements=statements,
            line=first.line if first else 1,
            col=first.col if first else 1,
        )

    # -- statements ---------------------------------------------------------
    def _statement(self) -> nodes.Node:
        token = self.current
        if token.type is TokenType.LET:
            return self._let_statement()
        if token.type is TokenType.CONST:
            return self._const_statement()
        if token.type is TokenType.IMPORT:
            return self._import_statement()
        if token.type is TokenType.CLASS:
            return self._class_statement()
        if token.type is TokenType.TRY:
            return self._try_statement()
        if token.type is TokenType.THROW:
            self._advance()
            value = self._expression()
            self._expect(TokenType.SEMICOLON, "expected ';' after throw value")
            return nodes.Throw(value=value, **self._at_node(token))
        if token.type is TokenType.FN and self._peek().type is TokenType.IDENT:
            return self._fn_declaration()
        if token.type is TokenType.IF:
            return self._if_statement()
        if token.type is TokenType.WHILE:
            return self._while_statement()
        if token.type is TokenType.FOR:
            return self._for_statement()
        if token.type is TokenType.RETURN:
            return self._return_statement()
        if token.type is TokenType.BREAK:
            self._advance()
            self._expect(TokenType.SEMICOLON, "expected ';' after 'break'")
            return nodes.Break(**self._at_node(token))
        if token.type is TokenType.CONTINUE:
            self._advance()
            self._expect(TokenType.SEMICOLON, "expected ';' after 'continue'")
            return nodes.Continue(**self._at_node(token))
        if token.type is TokenType.LBRACE:
            block = self._block()
            self._optional_semicolon()
            return block
        if token.type is TokenType.SEMICOLON:
            self._advance()
            return nodes.Block(statements=[], **self._at_node(token))
        return self._expression_statement()

    def _let_statement(self) -> nodes.Let:
        token = self._advance()  # let
        name = self._expect(TokenType.IDENT, "expected a variable name after 'let'")
        self._expect(TokenType.ASSIGN, "expected '=' in declaration")
        value = self._expression()
        self._expect(TokenType.SEMICOLON, "expected ';' after declaration")
        return nodes.Let(name=name.value, value=value, **self._at_node(token))

    def _const_statement(self) -> nodes.ConstDecl:
        token = self._advance()  # const
        name = self._expect(TokenType.IDENT, "expected a constant name after 'const'")
        self._expect(TokenType.ASSIGN, "expected '=' in constant declaration")
        value = self._expression()
        self._expect(TokenType.SEMICOLON, "expected ';' after declaration")
        return nodes.ConstDecl(name=name.value, value=value, **self._at_node(token))

    def _import_statement(self) -> nodes.Import:
        token = self._advance()  # import
        path_token = self._expect(TokenType.STRING, "expected a module path string after 'import'")
        if not isinstance(path_token.value, str):
            self._error("import path must be a plain string (no interpolation)", path_token)
        alias = None
        if self._match(TokenType.AS):
            alias = self._expect(TokenType.IDENT, "expected a name after 'as'").value
        self._expect(TokenType.SEMICOLON, "expected ';' after import")
        if alias is None:
            alias = _default_module_name(path_token.value)
        return nodes.Import(path=path_token.value, alias=alias, **self._at_node(token))

    def _class_statement(self) -> nodes.ClassDecl:
        token = self._advance()  # class
        name = self._expect(TokenType.IDENT, "expected a class name after 'class'")
        superclass = None
        if self._match(TokenType.EXTENDS):
            superclass = self._postfix()
        self._expect(TokenType.LBRACE, "expected '{' to start class body")
        methods = []
        while not self._check(TokenType.RBRACE):
            if self._check(TokenType.EOF):
                self._error("expected '}' to close class body; found end of input")
            if self._match(TokenType.SEMICOLON):
                continue
            if not self._check(TokenType.FN):
                self._error(
                    f"expected a method ('fn ...') in class body; found {_describe(self.current)}"
                )
            methods.append(self._fn_declaration())
        self._advance()  # }
        self._optional_semicolon()
        return nodes.ClassDecl(
            name=name.value, superclass=superclass, methods=methods, **self._at_node(token)
        )

    def _try_statement(self) -> nodes.Try:
        token = self._advance()  # try
        body = self._block()
        catch_name = None
        catch_body = None
        finally_body = None
        if self._match(TokenType.CATCH):
            if self._check(TokenType.IDENT):
                catch_name = self._advance().value
            catch_body = self._block()
        if self._match(TokenType.FINALLY):
            finally_body = self._block()
        if catch_body is None and finally_body is None:
            self._error("expected 'catch' or 'finally' after try block")
        self._optional_semicolon()
        return nodes.Try(
            body=body,
            catch_name=catch_name,
            catch_body=catch_body,
            finally_body=finally_body,
            **self._at_node(token),
        )

    def _fn_declaration(self) -> nodes.FnDecl:
        token = self._advance()  # fn
        name = self._expect(TokenType.IDENT, "expected a function name after 'fn'")
        params, param_types = self._parameters()
        return_type = self._return_type()
        body = self._block()
        self._optional_semicolon()
        return nodes.FnDecl(
            name=name.value,
            params=params,
            body=body,
            param_types=param_types,
            return_type=return_type,
            **self._at_node(token),
        )

    def _parameters(self) -> tuple[list[str], list]:
        self._expect(TokenType.LPAREN, "expected '('")
        params: list[str] = []
        param_types: list = []
        if not self._check(TokenType.RPAREN):
            while True:
                param = self._expect(TokenType.IDENT, "expected a parameter name")
                params.append(param.value)
                param_types.append(self._optional_type_annotation())
                if not self._match(TokenType.COMMA):
                    break
        self._expect(TokenType.RPAREN, "expected ')' after parameters")
        return params, param_types

    def _optional_type_annotation(self):
        if not self._match(TokenType.COLON):
            return None
        return self._type_name()

    def _type_name(self) -> str:
        token = self._expect(TokenType.IDENT, "expected a type name")
        name = token.value
        while self._match(TokenType.DOT):
            part = self._expect(TokenType.IDENT, "expected a name after '.' in type")
            name += "." + part.value
        return name

    def _return_type(self):
        if not self._match(TokenType.ARROW):
            return None
        return self._type_name()

    def _if_statement(self) -> nodes.If:
        token = self._advance()  # if
        condition = self._expression()
        then_branch = self._block()
        else_branch = None
        if self._match(TokenType.ELSE):
            if self._check(TokenType.IF):
                else_branch = self._if_statement()
            else:
                else_branch = self._block()
        self._optional_semicolon()
        return nodes.If(
            condition=condition,
            then_branch=then_branch,
            else_branch=else_branch,
            **self._at_node(token),
        )

    def _while_statement(self) -> nodes.While:
        token = self._advance()  # while
        condition = self._expression()
        body = self._block()
        self._optional_semicolon()
        return nodes.While(condition=condition, body=body, **self._at_node(token))

    def _for_statement(self) -> nodes.For:
        token = self._advance()  # for
        name = self._expect(TokenType.IDENT, "expected a loop variable after 'for'")
        self._expect(TokenType.IN, "expected 'in' after loop variable")
        iterable = self._expression()
        body = self._block()
        self._optional_semicolon()
        return nodes.For(
            var=name.value, iterable=iterable, body=body, **self._at_node(token)
        )

    def _return_statement(self) -> nodes.Return:
        token = self._advance()  # return
        value = None
        if not self._check(TokenType.SEMICOLON):
            value = self._expression()
        self._expect(TokenType.SEMICOLON, "expected ';' after return value")
        return nodes.Return(value=value, **self._at_node(token))

    def _block(self) -> nodes.Block:
        token = self._expect(TokenType.LBRACE, "expected '{'")
        statements = []
        while not self._check(TokenType.RBRACE):
            if self._check(TokenType.EOF):
                self._error("expected '}' to close block; found end of input")
            statements.append(self._statement())
        self._advance()  # }
        return nodes.Block(statements=statements, **self._at_node(token))

    def _expression_statement(self) -> nodes.Node:
        expr = self._expression()
        if self.current.type in _ASSIGN_OPS:
            op_token = self._advance()
            if not isinstance(expr, (nodes.Variable, nodes.Index, nodes.Member)):
                self._error("invalid assignment target", op_token)
            value = self._expression()
            self._expect(TokenType.SEMICOLON, "expected ';' after assignment")
            return nodes.Assign(
                target=expr,
                op=_ASSIGN_OPS[op_token.type],
                value=value,
                line=expr.line,
                col=expr.col,
            )
        self._expect(TokenType.SEMICOLON, "expected ';' after expression")
        return nodes.ExprStmt(expr=expr, line=expr.line, col=expr.col)

    # -- expressions ----------------------------------------------------------
    def _expression(self) -> nodes.Node:
        return self._ternary()

    def _ternary(self) -> nodes.Node:
        condition = self._or()
        token = self._match(TokenType.QUESTION)
        if token is not None:
            then_expr = self._expression()
            self._expect(TokenType.COLON, "expected ':' in conditional expression")
            else_expr = self._expression()
            return nodes.Ternary(
                condition=condition,
                then_expr=then_expr,
                else_expr=else_expr,
                **self._at_node(token),
            )
        return condition

    def _or(self) -> nodes.Node:
        left = self._and()
        while (token := self._match(TokenType.OR)) is not None:
            right = self._and()
            left = nodes.Logical(op="||", left=left, right=right, **self._at_node(token))
        return left

    def _and(self) -> nodes.Node:
        left = self._equality()
        while (token := self._match(TokenType.AND)) is not None:
            right = self._equality()
            left = nodes.Logical(op="&&", left=left, right=right, **self._at_node(token))
        return left

    def _equality(self) -> nodes.Node:
        left = self._comparison()
        while (token := self._match(TokenType.EQUAL_EQUAL, TokenType.BANG_EQUAL)) is not None:
            right = self._comparison()
            left = nodes.Binary(op=token.value, left=left, right=right, **self._at_node(token))
        return left

    def _comparison(self) -> nodes.Node:
        left = self._term()
        while (
            token := self._match(
                TokenType.LESS, TokenType.LESS_EQUAL, TokenType.GREATER, TokenType.GREATER_EQUAL
            )
        ) is not None:
            right = self._term()
            left = nodes.Binary(op=token.value, left=left, right=right, **self._at_node(token))
        return left

    def _term(self) -> nodes.Node:
        left = self._factor()
        while (token := self._match(TokenType.PLUS, TokenType.MINUS)) is not None:
            right = self._factor()
            left = nodes.Binary(op=token.value, left=left, right=right, **self._at_node(token))
        return left

    def _factor(self) -> nodes.Node:
        left = self._unary()
        while (
            token := self._match(TokenType.STAR, TokenType.SLASH, TokenType.PERCENT)
        ) is not None:
            right = self._unary()
            left = nodes.Binary(op=token.value, left=left, right=right, **self._at_node(token))
        return left

    def _unary(self) -> nodes.Node:
        token = self._match(TokenType.BANG, TokenType.MINUS)
        if token is not None:
            operand = self._unary()
            return nodes.Unary(op=token.value, operand=operand, **self._at_node(token))
        return self._power()

    def _power(self) -> nodes.Node:
        left = self._postfix()
        token = self._match(TokenType.POWER)
        if token is not None:
            right = self._unary()
            return nodes.Binary(op="**", left=left, right=right, **self._at_node(token))
        return left

    def _postfix(self) -> nodes.Node:
        expr = self._primary()
        while True:
            token = self.current
            if self._match(TokenType.LPAREN):
                args = []
                if not self._check(TokenType.RPAREN):
                    while True:
                        args.append(self._expression())
                        if not self._match(TokenType.COMMA):
                            break
                        if self._check(TokenType.RPAREN):
                            break
                self._expect(TokenType.RPAREN, "expected ')' after arguments")
                expr = nodes.Call(callee=expr, args=args, **self._at_node(token))
            elif self._match(TokenType.LBRACKET):
                index = self._expression()
                self._expect(TokenType.RBRACKET, "expected ']' after index")
                expr = nodes.Index(obj=expr, index=index, **self._at_node(token))
            elif self._match(TokenType.DOT):
                member = self._expect(TokenType.IDENT, "expected a member name after '.'")
                expr = nodes.Member(obj=expr, name=member.value, **self._at_node(token))
            else:
                return expr

    def _primary(self) -> nodes.Node:
        token = self.current

        if token.type is TokenType.STRING:
            self._advance()
            if isinstance(token.value, list):
                parts = []
                for part in token.value:
                    if part[0] == "lit":
                        parts.append(nodes.Literal(value=part[1], **self._at_node(token)))
                    else:
                        parts.append(
                            self._interpolation_expr(part[1], part[2], part[3])
                        )
                return nodes.StringInterp(parts=parts, **self._at_node(token))
            return nodes.Literal(value=token.value, **self._at_node(token))
        if token.type in (TokenType.INT, TokenType.FLOAT):
            self._advance()
            return nodes.Literal(value=token.value, **self._at_node(token))
        if token.type is TokenType.SUPER:
            self._advance()
            return nodes.Super(**self._at_node(token))
        if token.type is TokenType.TRUE:
            self._advance()
            return nodes.Literal(value=True, **self._at_node(token))
        if token.type is TokenType.FALSE:
            self._advance()
            return nodes.Literal(value=False, **self._at_node(token))
        if token.type is TokenType.NIL:
            self._advance()
            return nodes.Literal(value=None, **self._at_node(token))
        if token.type is TokenType.IDENT:
            self._advance()
            return nodes.Variable(name=token.value, **self._at_node(token))
        if self._match(TokenType.LPAREN):
            expr = self._expression()
            self._expect(TokenType.RPAREN, "expected ')' after expression")
            return expr
        if self._check(TokenType.LBRACKET):
            return self._list_literal()
        if self._check(TokenType.LBRACE):
            return self._dict_literal()
        if token.type is TokenType.FN:
            self._advance()
            params, param_types = self._parameters()
            return_type = self._return_type()
            body = self._block()
            return nodes.FuncExpr(
                params=params,
                body=body,
                param_types=param_types,
                return_type=return_type,
                **self._at_node(token),
            )

        self._error(f"expected an expression; found {_describe(token)}")
        raise AssertionError("unreachable")

    def _interpolation_expr(self, source: str, line: int, col: int) -> nodes.Node:
        """Parse one `${...}` / `$name` snippet and shift its positions to the string."""
        try:
            sub = Parser(tokenize(source))
            expr = sub._expression()
            if not sub._check(TokenType.EOF):
                sub._error("expected end of interpolation expression")
        except LexError as exc:
            raise ParseError(f"invalid string interpolation: {exc.message}", line, col) from exc
        except ParseError as exc:
            raise ParseError(exc.message, line, col, at_eof=exc.at_eof) from exc
        _offset_positions(expr, line - 1, col - 1)
        return expr

    def _list_literal(self) -> nodes.Node:
        token = self._advance()  # [
        if self._match(TokenType.RBRACKET):
            return nodes.ListLit(items=[], **self._at_node(token))
        first = self._expression()
        if self._match(TokenType.FOR):
            var = self._expect(TokenType.IDENT, "expected a loop variable after 'for'")
            self._expect(TokenType.IN, "expected 'in' in comprehension")
            iterable = self._expression()
            condition = None
            if self._match(TokenType.IF):
                condition = self._expression()
            self._expect(TokenType.RBRACKET, "expected ']' after comprehension")
            return nodes.ListComp(
                expr=first,
                var=var.value,
                iterable=iterable,
                condition=condition,
                **self._at_node(token),
            )
        items = [first]
        while self._match(TokenType.COMMA):
            if self._check(TokenType.RBRACKET):
                break
            items.append(self._expression())
        self._expect(TokenType.RBRACKET, "expected ']' after list elements")
        return nodes.ListLit(items=items, **self._at_node(token))

    def _dict_literal(self) -> nodes.DictLit:
        token = self._advance()  # {
        pairs = []
        if not self._check(TokenType.RBRACE):
            while True:
                key = self._expression()
                self._expect(TokenType.COLON, "expected ':' after dictionary key")
                value = self._expression()
                pairs.append((key, value))
                if not self._match(TokenType.COMMA):
                    break
                if self._check(TokenType.RBRACE):
                    break
        self._expect(TokenType.RBRACE, "expected '}' after dictionary entries")
        return nodes.DictLit(pairs=pairs, **self._at_node(token))


def _default_module_name(path: str) -> str:
    stem = path.replace("\\", "/").rstrip("/").split("/")[-1]
    if stem.endswith(".zw"):
        stem = stem[:-3]
    stem = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in stem)
    if not stem:
        stem = "module"
    if stem[0].isdigit():
        stem = "_" + stem
    return stem


def _offset_positions(node, line_delta: int, col_delta: int) -> None:
    seen = set()

    def visit(target):
        if id(target) in seen or not dataclasses.is_dataclass(target):
            return
        seen.add(id(target))
        first_line = target.line == 1
        target.line += line_delta
        if first_line:
            target.col += col_delta
        for field_info in dataclasses.fields(target):
            value = getattr(target, field_info.name)
            if isinstance(value, nodes.Node):
                visit(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, nodes.Node):
                        visit(item)
                    elif isinstance(item, tuple):
                        for sub in item:
                            if isinstance(sub, nodes.Node):
                                visit(sub)

    visit(node)


def parse(source: str) -> nodes.Program:
    """Lex and parse Zwoz source into a Program AST."""
    return Parser(tokenize(source)).parse_program()
