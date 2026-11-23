"""Turn a web page into Markdown, and build Google-dork search queries.

Two jobs, both pure so they can be tested without a network:

* ``html_to_markdown`` converts an HTML document into Markdown a model (or a
  human) can read: headings, paragraphs, links, images, lists, code fences,
  blockquotes and GFM tables. ``web_fetch`` returns plain text, which loses
  every one of those - the page arrives as a wall of sentences with no
  structure, no link targets and no code fences. This keeps the shape.
* ``build_dork_query`` assembles the advanced-search operators - ``site:``,
  ``filetype:``, ``intitle:``, ``inurl:``, an exact phrase, exclusions - so a
  request can be aimed at one site, one kind of file, or one page.

The module is deliberately free of nexus imports and of any I/O: the handler
that does the fetching and the searching lives in ``extended_tools.py``, next
to the search chain it reuses.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

__all__ = [
    "build_dork_query",
    "extract_dork_operators",
    "extract_title",
    "html_to_markdown",
    "render_search_markdown",
]

# Tags whose content is never page content.
_SKIP_TAGS = {"script", "style", "noscript", "svg", "canvas", "iframe", "template"}

# Void elements: they never have an end tag.
_VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}

# Block-level containers: text inside them is its own paragraph.
_CONTAINER_TAGS = {
    "address",
    "article",
    "aside",
    "body",
    "dd",
    "details",
    "div",
    "dl",
    "dt",
    "fieldset",
    "figcaption",
    "figure",
    "footer",
    "form",
    "header",
    "html",
    "main",
    "nav",
    "section",
    "summary",
}

# The operators a dork query can carry.
DORK_OPERATORS = (
    "site",
    "filetype",
    "intitle",
    "inurl",
    "ext",
    "allinurl",
    "allintitle",
    "related",
    "cache",
    "before",
    "after",
    "define",
)

_OPERATOR_RE = re.compile(r"(?:^|\s)(" + "|".join(DORK_OPERATORS) + r"):(\S+)", re.IGNORECASE)


def _clean_inline(text: str) -> str:
    """Collapse the whitespace of an inline run of text.

    HTML treats a newline in the source as a space, so the only newlines that
    survive here are the ones a ``<br>`` put there.
    """
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{2,}", "\n", text)
    text = text.strip()
    if "\n" in text:
        # A hard break: markdown needs two trailing spaces to keep the line.
        text = text.replace("\n", "  \n")
    return text


def _escape_cell(text: str) -> str:
    """A table cell cannot contain a raw pipe or a newline."""
    return text.replace("|", "\\|").replace("\n", " ").strip()


class _MarkdownParser(HTMLParser):
    """Convert HTML into Markdown blocks.

    The converter is a small state machine: inline text accumulates in a
    buffer, block-level tags close that buffer and start a new one, and the
    finished blocks are joined with a blank line.
    """

    def __init__(self, base_url: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title = ""
        self._blocks: list[str] = []
        self._inline: list[list[str]] = [[]]
        self._skip_depth = 0
        self._in_title = False
        self._title_parts: list[str] = []
        self._heading: int | None = None
        self._pre: list[str] | None = None
        self._pre_lang = ""
        self._code_depth = 0
        self._lists: list[dict[str, Any]] = []
        self._open_items: list[dict[str, Any]] = []
        self._quote_depth = 0
        self._links: list[dict[str, Any]] = []
        self._table_rows: list[list[str]] = []
        self._table_row: list[str] | None = None

    # -- buffers ---------------------------------------------------------
    @property
    def _buf(self) -> list[str]:
        return self._inline[-1]

    def _push_inline(self) -> None:
        self._inline.append([])

    def _pop_inline(self) -> str:
        return _clean_inline("".join(self._inline.pop()))

    def _drain(self) -> str:
        text = _clean_inline("".join(self._buf))
        self._buf.clear()
        return text

    # -- blocks ----------------------------------------------------------
    def _flush_paragraph(self, text: str) -> None:
        """Finish a run of inline text as a paragraph."""
        text = _clean_inline(text)
        if not text:
            return
        self._flush_raw(text)

    def _flush_raw(self, text: str) -> None:
        """Finish a block whose line structure is already Markdown.

        A list, a table and a code fence carry their own newlines, and a
        paragraph's newlines are hard breaks. Treating them alike mangles
        all three, so the structured blocks bypass the inline cleaner.
        """
        if not text.strip():
            return
        if self._quote_depth:
            text = "\n".join("> " + line if line else ">" for line in text.splitlines())
        self._blocks.append(text.rstrip())

    def _close_block(self, text: str) -> None:
        """Finish a block, unless it belongs inside a list item."""
        if not text:
            return
        if self._open_items:
            self._buf.append(text)
        else:
            self._flush_paragraph(text)

    # -- attributes ------------------------------------------------------
    @staticmethod
    def _attr(attrs: list[tuple[str, str | None]], name: str) -> str:
        for key, value in attrs:
            if key.lower() == name:
                return (value or "").strip()
        return ""

    def _absolute(self, href: str) -> str:
        href = href.strip()
        if not href or href.startswith("#"):
            return ""
        if href.lower().startswith(("javascript:", "mailto:", "tel:", "data:")):
            return ""
        if not self.base_url:
            return href
        try:
            absolute = urljoin(self.base_url, href)
        except ValueError:
            return href
        if urlparse(absolute).scheme in {"http", "https"}:
            return absolute
        return href

    # -- HTMLParser hooks ------------------------------------------------
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()

        if self._skip_depth:
            if tag in _SKIP_TAGS:
                self._skip_depth += 1
            return
        if tag in _SKIP_TAGS:
            self._skip_depth = 1
            return
        if tag == "title":
            self._in_title = True
            return

        if self._pre is not None:
            # Inside a code block only the language of the code element matters.
            if tag == "code":
                self._code_depth += 1
                classes = self._attr(attrs, "class")
                match = re.search(r"(?:language|lang)-([\w+#.-]+)", classes)
                if match:
                    self._pre_lang = match.group(1)
            return

        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._close_block(self._drain())
            self._heading = int(tag[1])
            self._push_inline()
            return

        if tag == "p":
            self._push_inline()
            return

        if tag in _CONTAINER_TAGS:
            self._close_block(self._drain())
            return

        if tag == "br":
            self._buf.append("\n")
            return

        if tag == "hr":
            self._close_block(self._drain())
            self._flush_raw("---")
            return

        if tag == "a":
            href = self._absolute(self._attr(attrs, "href"))
            if href:
                self._links.append({"href": href, "start": len(self._buf)})
            return

        if tag == "img":
            src = self._absolute(self._attr(attrs, "src"))
            if src:
                alt = self._attr(attrs, "alt").strip()
                self._buf.append(f"![{alt}]({src})")
            return

        if tag in {"strong", "b"}:
            self._buf.append("**")
            return

        if tag in {"em", "i"}:
            self._buf.append("*")
            return

        if tag in {"del", "s", "strike"}:
            self._buf.append("~~")
            return

        if tag == "code":
            self._code_depth += 1
            self._buf.append("`")
            return

        if tag == "pre":
            self._close_block(self._drain())
            self._pre = []
            self._pre_lang = ""
            return

        if tag in {"ul", "ol"}:
            self._close_block(self._drain())
            self._lists.append(
                {
                    "ordered": tag == "ol",
                    "items": [],
                    "counter": 0,
                    "depth": len(self._lists),
                }
            )
            return

        if tag == "li":
            self._close_block(self._drain())
            self._push_inline()
            self._open_items.append({"children": []})
            return

        if tag == "blockquote":
            self._quote_depth += 1
            return

        if tag == "table":
            self._close_block(self._drain())
            self._table_rows = []
            return

        if tag == "tr":
            self._table_row = []
            return

        if tag in {"th", "td"}:
            self._push_inline()
            return

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()

        if self._skip_depth:
            if tag in _SKIP_TAGS:
                self._skip_depth -= 1
            return

        if tag == "title":
            self._in_title = False
            self.title = _clean_inline(" ".join(self._title_parts))
            return

        if self._pre is not None:
            if tag == "code":
                self._code_depth = max(0, self._code_depth - 1)
                return
            if tag == "pre":
                code = "".join(self._pre).strip("\n")
                language = self._pre_lang
                self._pre = None
                self._pre_lang = ""
                if code:
                    self._flush_raw(f"```{language}\n{code}\n```")
                return
            return

        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            text = self._pop_inline()
            self._heading = None
            if text:
                self._flush_paragraph(f"{'#' * int(tag[1])} {text}")
            return

        if tag == "p":
            text = self._pop_inline()
            self._close_block(text)
            return

        if tag in _CONTAINER_TAGS:
            self._close_block(self._drain())
            return

        if tag == "a":
            if not self._links:
                return
            link = self._links.pop()
            text = _clean_inline("".join(self._buf[link["start"] :]))
            del self._buf[link["start"] :]
            self._buf.append(f"[{text}]({link['href']})" if text else text)
            return

        if tag in {"strong", "b"}:
            self._buf.append("**")
            return

        if tag in {"em", "i"}:
            self._buf.append("*")
            return

        if tag in {"del", "s", "strike"}:
            self._buf.append("~~")
            return

        if tag == "code":
            self._code_depth = max(0, self._code_depth - 1)
            self._buf.append("`")
            return

        if tag in {"ul", "ol"}:
            self._close_list()
            return

        if tag == "li":
            self._close_item()
            return

        if tag == "blockquote":
            self._close_block(self._drain())
            self._quote_depth = max(0, self._quote_depth - 1)
            return

        if tag in {"th", "td"}:
            text = self._pop_inline()
            if self._table_row is not None:
                self._table_row.append(text)
            return

        if tag == "tr":
            if self._table_row is not None:
                self._table_rows.append(self._table_row)
            self._table_row = None
            return

        if tag == "table":
            self._render_table()
            return

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._pre is not None:
            self._pre.append(data)
            return
        self._buf.append(data.replace("\n", " ").replace("\t", " "))

    # -- lists -----------------------------------------------------------
    def _close_item(self) -> None:
        if not self._lists:
            return
        text = self._pop_inline()
        children: list[str] = []
        if self._open_items:
            children = self._open_items.pop().get("children", [])
        context = self._lists[-1]
        marker = f"{context['counter'] + 1}. " if context["ordered"] else "- "
        context["counter"] += 1
        lines = text.splitlines()
        item = marker + (lines[0] if lines else "")
        for line in lines[1:]:
            item += "\n" + " " * len(marker) + line
        for child in children:
            item += "\n" + child
        context["items"].append(item)

    def _close_list(self) -> None:
        if not self._lists:
            return
        context = self._lists.pop()
        if not context["items"]:
            return
        rendered = "\n".join(context["items"])
        if self._open_items:
            # A nested list: indent it under the item that holds it.
            parent = self._lists[-1] if self._lists else None
            width = 3 if parent and parent["ordered"] else 2
            indented = "\n".join((" " * width + line if line else line) for line in rendered.splitlines())
            self._open_items[-1]["children"].append(indented)
            return
        self._flush_raw(rendered)

    # -- tables ----------------------------------------------------------
    def _render_table(self) -> None:
        rows = self._table_rows
        self._table_rows = []
        if not rows:
            return
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        header, body = rows[0], rows[1:]
        lines = ["| " + " | ".join(_escape_cell(cell) for cell in header) + " |"]
        lines.append("| " + " | ".join("---" for _ in range(width)) + " |")
        for row in body:
            lines.append("| " + " | ".join(_escape_cell(cell) for cell in row) + " |")
        self._flush_raw("\n".join(lines))

    # -- result ----------------------------------------------------------
    def markdown(self, *, include_title: bool = False) -> str:
        self._close_block(self._drain())
        parts: list[str] = []
        if include_title and self.title:
            parts.append(f"# {self.title}")
        parts.extend(self._blocks)
        return "\n\n".join(parts).strip()


def html_to_markdown(html: str, base_url: str = "", *, include_title: bool = False) -> str:
    """Convert an HTML document to Markdown.

    ``base_url`` resolves relative links and image sources against the page
    they came from, so a link in the Markdown still points at the real page.
    A malformed document loses the part that failed to parse, not the rest.
    """
    parser = _MarkdownParser(base_url)
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:
        pass
    return parser.markdown(include_title=include_title)


def extract_title(html: str) -> str:
    """The ``<title>`` of a document, or an empty string."""
    parser = _MarkdownParser("")
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:
        pass
    return parser.title


def build_dork_query(
    query: str = "",
    *,
    site: str = "",
    filetype: str = "",
    intitle: str = "",
    inurl: str = "",
    exact: str = "",
    exclude: str | list[str] | tuple[str, ...] | None = None,
) -> str:
    """Build a search query with Google's advanced-search operators.

    The free text is kept as it is; the operator fields are appended. An
    operator the query already carries is not repeated, and an exact phrase
    is quoted. Exclusions may be a list or a comma-separated string and
    become ``-term``.
    """
    parts: list[str] = []
    text = " ".join(str(query or "").split())
    if exact:
        phrase = f'"{str(exact).strip()}"'
        if phrase.lower() not in text.lower():
            parts.append(phrase)
    if text:
        parts.append(text)

    joined = " ".join(parts).lower()
    for operator, value in (
        ("site", site),
        ("filetype", filetype),
        ("intitle", intitle),
        ("inurl", inurl),
    ):
        value = str(value or "").strip()
        if not value:
            continue
        token = f"{operator}:{value}"
        if token.lower() not in joined:
            parts.append(token)
            joined = f"{joined} {token.lower()}"

    if isinstance(exclude, (list, tuple, set)):
        raw_exclusions = [str(item) for item in exclude]
    else:
        raw_exclusions = str(exclude or "").split(",")
    for value in raw_exclusions:
        value = value.strip()
        if not value:
            continue
        token = value if value.startswith("-") else f"-{value}"
        if token.lower() not in joined:
            parts.append(token)
            joined = f"{joined} {token.lower()}"

    return " ".join(parts).strip()


def extract_dork_operators(query: str) -> dict[str, str]:
    """The operators a query already carries, as ``{operator: value}``."""
    found: dict[str, str] = {}
    for match in _OPERATOR_RE.finditer(str(query or "")):
        found.setdefault(match.group(1).lower(), match.group(2))
    return found


def render_search_markdown(
    query: str,
    results: list[dict[str, Any]],
    pages: list[dict[str, Any]] | None = None,
    *,
    source: str = "",
) -> str:
    """Render a search - and the pages it led to - as Markdown."""
    blocks: list[str] = [f"### Search results for: {query}"]
    if source:
        blocks[0] += f"  _(via {source})_"

    if not results:
        blocks.append("_No results._")
    else:
        lines: list[str] = []
        for index, item in enumerate(results, 1):
            title = str(item.get("title") or item.get("url") or "result").strip()
            url = str(item.get("url") or "").strip()
            snippet = str(item.get("snippet") or "").strip()
            line = f"{index}. [{title}]({url})" if url else f"{index}. {title}"
            if snippet:
                line += f" - {snippet}"
            lines.append(line)
        blocks.append("\n".join(lines))

    for page in pages or []:
        title = str(page.get("title") or page.get("url") or "Page").strip()
        url = str(page.get("url") or "").strip()
        header = f"### {title}"
        if url:
            header += f" - <{url}>"
        blocks.append(header)
        body = str(page.get("markdown") or "").strip()
        blocks.append(body if body else "_(no content)_")

    return "\n\n".join(blocks)
