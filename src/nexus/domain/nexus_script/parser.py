"""Recursive-descent parser for NexusScript."""

from __future__ import annotations

from nexus.domain.nexus_script.ast_nodes import (
    ArrayLit,
    AssignStmt,
    BinaryOp,
    CallExpr,
    CompileError,
    Expr,
    ExprStmt,
    FnDecl,
    ForEachStmt,
    Ident,
    IfStmt,
    IndexExpr,
    LetStmt,
    Literal,
    MapLit,
    MemberExpr,
    Program,
    ReturnStmt,
    Stmt,
    UnaryOp,
    WhileStmt,
)
from nexus.domain.nexus_script.lexer import Token, TokenKind, tokenize

MAX_AST_DEPTH = 64


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self._tokens = tokens
        self._pos = 0
        self._depth = 0

    def _cur(self) -> Token:
        return self._tokens[self._pos]

    def _peek(self, offset: int = 1) -> Token:
        idx = self._pos + offset
        if idx >= len(self._tokens):
            return self._tokens[-1]
        return self._tokens[idx]

    def _advance(self) -> Token:
        tok = self._tokens[self._pos]
        if tok.kind is not TokenKind.EOF:
            self._pos += 1
        return tok

    def _match(self, *kinds: TokenKind) -> Token | None:
        if self._cur().kind in kinds:
            return self._advance()
        return None

    def _expect(self, kind: TokenKind, what: str) -> Token:
        tok = self._cur()
        if tok.kind is not kind:
            raise CompileError(f"expected {what}, got {tok.kind.value}", tok.span)
        return self._advance()

    def _enter(self) -> None:
        self._depth += 1
        if self._depth > MAX_AST_DEPTH:
            raise CompileError(f"nesting exceeds maximum AST depth ({MAX_AST_DEPTH})", self._cur().span)

    def _exit(self) -> None:
        self._depth -= 1

    def parse_program(self) -> Program:
        stmts: list[Stmt] = []
        while self._cur().kind is not TokenKind.EOF:
            stmts.append(self._parse_stmt())
        return Program(body=tuple(stmts))

    def _parse_block(self) -> tuple[Stmt, ...]:
        self._enter()
        try:
            self._expect(TokenKind.LBRACE, "'{'")
            stmts: list[Stmt] = []
            while self._cur().kind not in {TokenKind.RBRACE, TokenKind.EOF}:
                stmts.append(self._parse_stmt())
            self._expect(TokenKind.RBRACE, "'}'")
            return tuple(stmts)
        finally:
            self._exit()

    def _consume_semi(self) -> None:
        self._match(TokenKind.SEMI)

    def _parse_stmt(self) -> Stmt:
        tok = self._cur()
        if tok.kind is TokenKind.LET:
            self._advance()
            name = self._expect(TokenKind.IDENT, "identifier after 'let'")
            self._expect(TokenKind.EQ, "'='")
            val = self._parse_expr()
            self._consume_semi()
            return LetStmt(span=tok.span, name=name.lexeme, value=val)

        if tok.kind is TokenKind.FN:
            self._advance()
            name = self._expect(TokenKind.IDENT, "function name")
            self._expect(TokenKind.LPAREN, "'('")
            params: list[str] = []
            if self._cur().kind is not TokenKind.RPAREN:
                params.append(self._expect(TokenKind.IDENT, "parameter name").lexeme)
                while self._match(TokenKind.COMMA) is not None:
                    params.append(self._expect(TokenKind.IDENT, "parameter name").lexeme)
            self._expect(TokenKind.RPAREN, "')'")
            body = self._parse_block()
            return FnDecl(span=tok.span, name=name.lexeme, params=tuple(params), body=body)

        if tok.kind is TokenKind.RETURN:
            self._advance()
            if self._cur().kind in {TokenKind.SEMI, TokenKind.RBRACE, TokenKind.EOF}:
                self._consume_semi()
                return ReturnStmt(span=tok.span, value=None)
            val = self._parse_expr()
            self._consume_semi()
            return ReturnStmt(span=tok.span, value=val)

        if tok.kind is TokenKind.IF:
            self._advance()
            cond = self._parse_expr()
            then_body = self._parse_block()
            else_body: tuple[Stmt, ...] = ()
            if self._match(TokenKind.ELSE) is not None:
                if self._cur().kind is TokenKind.IF:
                    else_body = (self._parse_stmt(),)
                else:
                    else_body = self._parse_block()
            return IfStmt(span=tok.span, condition=cond, then_body=then_body, else_body=else_body)

        if tok.kind is TokenKind.WHILE:
            self._advance()
            cond = self._parse_expr()
            body = self._parse_block()
            return WhileStmt(span=tok.span, condition=cond, body=body)

        if tok.kind is TokenKind.FOR:
            self._advance()
            var_tok = self._expect(TokenKind.IDENT, "loop variable name")
            self._expect(TokenKind.IN, "'in'")
            iterable = self._parse_expr()
            body = self._parse_block()
            return ForEachStmt(span=tok.span, var_name=var_tok.lexeme, iterable=iterable, body=body)

        if tok.kind is TokenKind.IDENT and self._peek().kind is TokenKind.EQ:
            name = self._advance()
            self._advance()
            val = self._parse_expr()
            self._consume_semi()
            return AssignStmt(span=name.span, name=name.lexeme, value=val)

        expr = self._parse_expr()
        self._consume_semi()
        return ExprStmt(span=expr.span, expr=expr)

    def _parse_expr(self) -> Expr:
        self._enter()
        try:
            return self._parse_or()
        finally:
            self._exit()

    def _parse_or(self) -> Expr:
        expr = self._parse_and()
        while (op := self._match(TokenKind.OR)) is not None:
            right = self._parse_and()
            expr = BinaryOp(span=op.span, op="or", left=expr, right=right)
        return expr

    def _parse_and(self) -> Expr:
        expr = self._parse_equality()
        while (op := self._match(TokenKind.AND)) is not None:
            right = self._parse_equality()
            expr = BinaryOp(span=op.span, op="and", left=expr, right=right)
        return expr

    def _parse_equality(self) -> Expr:
        expr = self._parse_comparison()
        while (op := self._match(TokenKind.EQEQ, TokenKind.NEQ)) is not None:
            right = self._parse_comparison()
            expr = BinaryOp(span=op.span, op=op.lexeme, left=expr, right=right)
        return expr

    def _parse_comparison(self) -> Expr:
        expr = self._parse_term()
        while (op := self._match(TokenKind.LT, TokenKind.LTE, TokenKind.GT, TokenKind.GTE)) is not None:
            right = self._parse_term()
            expr = BinaryOp(span=op.span, op=op.lexeme, left=expr, right=right)
        return expr

    def _parse_term(self) -> Expr:
        expr = self._parse_factor()
        while (op := self._match(TokenKind.PLUS, TokenKind.MINUS)) is not None:
            right = self._parse_factor()
            expr = BinaryOp(span=op.span, op=op.lexeme, left=expr, right=right)
        return expr

    def _parse_factor(self) -> Expr:
        expr = self._parse_unary()
        while (op := self._match(TokenKind.STAR, TokenKind.SLASH, TokenKind.PERCENT)) is not None:
            right = self._parse_unary()
            expr = BinaryOp(span=op.span, op=op.lexeme, left=expr, right=right)
        return expr

    def _parse_unary(self) -> Expr:
        if (op := self._match(TokenKind.MINUS, TokenKind.NOT)) is not None:
            operand = self._parse_unary()
            return UnaryOp(span=op.span, op=op.lexeme, operand=operand)
        return self._parse_postfix()

    def _parse_postfix(self) -> Expr:
        expr = self._parse_primary()
        while True:
            prev_line = self._tokens[self._pos - 1].span.line if self._pos > 0 else self._cur().span.line
            same_line = self._cur().span.line == prev_line
            if same_line and (lp := self._match(TokenKind.LPAREN)) is not None:
                args: list[Expr] = []
                if self._cur().kind is not TokenKind.RPAREN:
                    args.append(self._parse_expr())
                    while self._match(TokenKind.COMMA) is not None:
                        if self._cur().kind is TokenKind.RPAREN:
                            break
                        args.append(self._parse_expr())
                self._expect(TokenKind.RPAREN, "')'")
                expr = CallExpr(span=lp.span, callee=expr, args=tuple(args))
            elif same_line and (lb := self._match(TokenKind.LBRACKET)) is not None:
                index = self._parse_expr()
                self._expect(TokenKind.RBRACKET, "']'")
                expr = IndexExpr(span=lb.span, target=expr, index=index)
            elif (dot := self._match(TokenKind.DOT)) is not None:
                member = self._expect(TokenKind.IDENT, "member name after '.'")
                expr = MemberExpr(span=dot.span, target=expr, name=member.lexeme)
            else:
                break
        return expr

    def _parse_primary(self) -> Expr:
        tok = self._cur()
        if tok.kind in {TokenKind.INT, TokenKind.FLOAT, TokenKind.STRING, TokenKind.TRUE, TokenKind.FALSE}:
            self._advance()
            return Literal(span=tok.span, value=tok.value)
        if tok.kind is TokenKind.NULL:
            self._advance()
            return Literal(span=tok.span, value=None)
        if tok.kind is TokenKind.IDENT:
            self._advance()
            return Ident(span=tok.span, name=tok.lexeme)
        if tok.kind is TokenKind.LPAREN:
            self._advance()
            expr = self._parse_expr()
            self._expect(TokenKind.RPAREN, "')'")
            return expr
        if tok.kind is TokenKind.LBRACKET:
            self._advance()
            elems: list[Expr] = []
            if self._cur().kind is not TokenKind.RBRACKET:
                elems.append(self._parse_expr())
                while self._match(TokenKind.COMMA) is not None:
                    if self._cur().kind is TokenKind.RBRACKET:
                        break
                    elems.append(self._parse_expr())
            self._expect(TokenKind.RBRACKET, "']'")
            return ArrayLit(span=tok.span, elements=tuple(elems))
        if tok.kind is TokenKind.LBRACE:
            self._advance()
            entries: list[tuple[str, Expr]] = []
            if self._cur().kind is not TokenKind.RBRACE:
                entries.append(self._parse_map_entry())
                while self._match(TokenKind.COMMA) is not None:
                    if self._cur().kind is TokenKind.RBRACE:
                        break
                    entries.append(self._parse_map_entry())
            self._expect(TokenKind.RBRACE, "'}'")
            return MapLit(span=tok.span, entries=tuple(entries))
        raise CompileError(f"unexpected token {tok.kind.value}", tok.span)

    def _parse_map_entry(self) -> tuple[str, Expr]:
        tok = self._cur()
        if tok.kind is TokenKind.STRING:
            self._advance()
            key = str(tok.value)
        elif tok.kind is TokenKind.IDENT:
            self._advance()
            key = tok.lexeme
        else:
            raise CompileError("map key must be a string or identifier", tok.span)
        self._expect(TokenKind.COLON, "':'")
        return key, self._parse_expr()


def parse_source(source: str) -> Program:
    """Lex and parse NexusScript source into a validated AST."""
    return _Parser(tokenize(source)).parse_program()
