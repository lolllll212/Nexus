import type { ReactNode } from "react";

const KEYWORDS: Record<string, string[]> = {
  python: [
    "async", "await", "def", "class", "return", "yield", "import", "from", "as", "with",
    "for", "in", "while", "if", "elif", "else", "try", "except", "finally", "raise", "pass",
    "lambda", "None", "True", "False", "and", "or", "not", "is", "global", "nonlocal",
    "assert", "break", "continue", "match", "case", "self", "dataclass", "frozen",
  ],
  typescript: [
    "const", "let", "var", "function", "return", "if", "else", "for", "while", "import",
    "from", "export", "default", "type", "interface", "extends", "implements", "class",
    "new", "await", "async", "try", "catch", "finally", "throw", "typeof", "keyof",
    "as", "readonly", "public", "private", "protected", "static", "enum", "satisfies",
    "true", "false", "null", "undefined", "this", "super", "void", "never", "unknown",
  ],
  javascript: [
    "const", "let", "var", "function", "return", "if", "else", "for", "while", "import",
    "from", "export", "default", "class", "new", "await", "async", "try", "catch",
    "throw", "typeof", "instanceof", "true", "false", "null", "undefined", "this",
  ],
  sql: [
    "SELECT", "FROM", "WHERE", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "ON", "GROUP",
    "BY", "ORDER", "LIMIT", "OFFSET", "AS", "WITH", "INSERT", "INTO", "VALUES", "UPDATE",
    "SET", "DELETE", "CREATE", "TABLE", "INDEX", "AND", "OR", "NOT", "NULL", "COUNT",
    "SUM", "OVER", "PARTITION", "ROWS", "BETWEEN", "HAVING", "DISTINCT", "UNION", "ALL",
  ],
  bash: [
    "sudo", "cd", "npm", "npx", "python", "pip", "git", "docker", "curl", "echo",
    "export", "source", "if", "then", "fi", "for", "do", "done", "while", "function",
  ],
  json: ["true", "false", "null"],
};

const ALIASES: Record<string, string> = {
  py: "python",
  ts: "typescript",
  tsx: "typescript",
  js: "javascript",
  jsx: "javascript",
  sh: "bash",
  shell: "bash",
  zsh: "bash",
  postgres: "sql",
  postgresql: "sql",
};

export type TokenKind =
  | "comment"
  | "string"
  | "number"
  | "keyword"
  | "function"
  | "property"
  | "plain";

const TOKEN_STYLES: Record<TokenKind, string> = {
  comment: "text-[#77857a] italic",
  string: "text-[#dcb887]",
  number: "text-[#b7a2ef]",
  keyword: "text-[#f0895e]",
  function: "text-[#8ac4e6]",
  property: "text-[#a9c9a4]",
  plain: "",
};

interface Token {
  value: string;
  kind: TokenKind;
}

export function tokenize(code: string, language: string): Token[] {
  const lang = ALIASES[language.toLowerCase()] ?? language.toLowerCase();
  const keywords = KEYWORDS[lang] ?? KEYWORDS.typescript;
  const keywordPattern = keywords.join("|").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const pattern = new RegExp(
    [
      "(\\/\\/[^\\n]*|#[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/)", // 1 comments
      "(\"(?:[^\"\\\\\\n]|\\\\.)*\"|'(?:[^'\\\\\\n]|\\\\.)*'|`(?:[^`\\\\]|\\\\.)*`)", // 2 strings
      "\\b(\\d+(?:\\.\\d+)?)\\b", // 3 numbers
      `\\b(${keywordPattern})\\b`, // 4 keywords
      "([A-Za-z_$][\\w$]*)(?=\\s*\\()", // 5 functions
      "\\b([A-Za-z_$][\\w$]*)(?=\\s*[:=])", // 6 properties
    ].join("|"),
    lang === "sql" ? "gi" : "g",
  );

  const tokens: Token[] = [];
  let cursor = 0;
  for (const match of code.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > cursor) tokens.push({ value: code.slice(cursor, index), kind: "plain" });
    const kind: TokenKind = match[1]
      ? "comment"
      : match[2]
        ? "string"
        : match[3]
          ? "number"
          : match[4]
            ? "keyword"
            : match[5]
              ? "function"
              : "property";
    tokens.push({ value: match[0], kind });
    cursor = index + match[0].length;
  }
  if (cursor < code.length) tokens.push({ value: code.slice(cursor), kind: "plain" });
  return tokens;
}

export function HighlightedCode({ code, language }: { code: string; language: string }) {
  const tokens = tokenize(code, language);
  return (
    <>
      {tokens.map((token, index): ReactNode => {
        if (token.kind === "plain") return token.value;
        return (
          <span key={index} className={TOKEN_STYLES[token.kind]}>
            {token.value}
          </span>
        );
      })}
    </>
  );
}
