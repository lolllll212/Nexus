"""Hand-written lexer for NexusScript with exact line/column spans."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from nexus.domain.nexus_script.ast_nodes import CompileError, Span

MAX_SOURCE_BYTES = 128_000


class TokenKind(str, Enum):
    INT = "INT"
    FLOAT = "FLOAT"
    STRING = "STRING"
    IDENT = "IDENT"
    LET = "LET"
    FN = "FN"
    RETURN = "RETURN"
    IF = "IF"
    ELSE = "ELSE"
    WHILE = "WHILE"
    FOR = "FOR"
    IN = "IN"
    TRUE = "TRUE"
    FALSE = "FALSE"
    NULL = "NULL"
    AND = "AND"
    OR = "OR"
    NOT = "NOT"
    PLUS = "PLUS"
    MINUS = "MINUS"
    STAR = "STAR"
    SLASH = "SLASH"
    PERCENT = "PERCENT"
    EQ = "EQ"
    EQEQ = "EQEQ"
    NEQ = "NEQ"
    LT = "LT"
    LTE = "LTE"
    GT = "GT"
    GTE = "GTE"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    LBRACKET = "LBRACKET"
    RBRACKET = "RBRACKET"
    LBRACE = "LBRACE"
    RBRACE = "RBRACE"
    COMMA = "COMMA"
    COLON = "COLON"
    DOT = "DOT"
    SEMI = "SEMI"
    EOF = "EOF"


KEYWORDS: dict[str, TokenKind] = {
    "let": TokenKind.LET,
    "fn": TokenKind.FN,
    "return": TokenKind.RETURN,
    "if": TokenKind.IF,
    "else": TokenKind.ELSE,
    "while": TokenKind.WHILE,
    "for": TokenKind.FOR,
    "in": TokenKind.IN,
    "true": TokenKind.TRUE,
    "false": TokenKind.FALSE,
    "null": TokenKind.NULL,
    "and": TokenKind.AND,
    "or": TokenKind.OR,
    "not": TokenKind.NOT,
}

_TWO_CHAR_OPS: dict[str, TokenKind] = {
    "==": TokenKind.EQEQ,
    "!=": TokenKind.NEQ,
    "<=": TokenKind.LTE,
    ">=": TokenKind.GTE,
}

_ONE_CHAR_OPS: dict[str, TokenKind] = {
    "+": TokenKind.PLUS,
    "-": TokenKind.MINUS,
    "*": TokenKind.STAR,
    "/": TokenKind.SLASH,
    "%": TokenKind.PERCENT,
    "=": TokenKind.EQ,
    "<": TokenKind.LT,
    ">": TokenKind.GT,
    "(": TokenKind.LPAREN,
    ")": TokenKind.RPAREN,
    "[": TokenKind.LBRACKET,
    "]": TokenKind.RBRACKET,
    "{": TokenKind.LBRACE,
    "}": TokenKind.RBRACE,
    ",": TokenKind.COMMA,
    ":": TokenKind.COLON,
    ".": TokenKind.DOT,
    ";": TokenKind.SEMI,
}

_ESCAPES: dict[str, str] = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "\\": "\\",
    '"': '"',
    "'": "'",
}


@dataclass(frozen=True, slots=True)
class Token:
    kind: TokenKind
    lexeme: str
    value: object
    span: Span


def tokenize(source: str) -> list[Token]:
    """Tokenize NexusScript source into a list of Tokens ending with EOF."""
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise CompileError(f"source exceeds maximum size of {MAX_SOURCE_BYTES} bytes", Span(1, 1))

    tokens: list[Token] = []
    n = len(source)
    i = 0
    line = 1
    col = 1

    while i < n:
        ch = source[i]
        if ch in " \t\r":
            i += 1
            col += 1
            continue
        if ch == "\n":
            i += 1
            line += 1
            col = 1
            continue
        # Line comment: // ...
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            i += 2
            col += 2
            while i < n and source[i] != "\n":
                i += 1
                col += 1
            continue

        span = Span(line, col)

        # String literal ("..." or '...')
        if ch in {'"', "'"}:
            quote = ch
            i += 1
            col += 1
            chars: list[str] = []
            closed = False
            while i < n:
                c = source[i]
                if c == "\\":
                    if i + 1 >= n:
                        raise CompileError("unterminated escape sequence", Span(line, col))
                    esc = source[i + 1]
                    if esc not in _ESCAPES:
                        raise CompileError(f"unsupported escape '\\{esc}'", Span(line, col))
                    chars.append(_ESCAPES[esc])
                    i += 2
                    col += 2
                    continue
                if c == quote:
                    i += 1
                    col += 1
                    closed = True
                    break
                if c == "\n":
                    line += 1
                    col = 1
                else:
                    col += 1
                chars.append(c)
                i += 1
            if not closed:
                raise CompileError("unterminated string literal", span)
            val = "".join(chars)
            tokens.append(Token(TokenKind.STRING, val, val, span))
            continue

        # Number literal
        if ch.isdigit():
            start = i
            is_float = False
            while i < n and source[i].isdigit():
                i += 1
                col += 1
            if i < n and source[i] == "." and i + 1 < n and source[i + 1].isdigit():
                is_float = True
                i += 1
                col += 1
                while i < n and source[i].isdigit():
                    i += 1
                    col += 1
            raw = source[start:i]
            if is_float:
                tokens.append(Token(TokenKind.FLOAT, raw, float(raw), span))
            else:
                tokens.append(Token(TokenKind.INT, raw, int(raw), span))
            continue

        # Identifier or keyword
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
                col += 1
            word = source[start:i]
            kind = KEYWORDS.get(word, TokenKind.IDENT)
            if kind is TokenKind.TRUE:
                tokens.append(Token(kind, word, True, span))
            elif kind is TokenKind.FALSE:
                tokens.append(Token(kind, word, False, span))
            elif kind is TokenKind.NULL:
                tokens.append(Token(kind, word, None, span))
            else:
                tokens.append(Token(kind, word, word, span))
            continue

        # Two-character operators
        two = source[i : i + 2]
        if two in _TWO_CHAR_OPS:
            tokens.append(Token(_TWO_CHAR_OPS[two], two, two, span))
            i += 2
            col += 2
            continue

        # Single-character operators and punctuation
        if ch in _ONE_CHAR_OPS:
            tokens.append(Token(_ONE_CHAR_OPS[ch], ch, ch, span))
            i += 1
            col += 1
            continue

        raise CompileError(f"unexpected character {ch!r}", span)

    tokens.append(Token(TokenKind.EOF, "", None, Span(line, col)))
    return tokens
