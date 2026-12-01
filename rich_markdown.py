# -*- coding: utf-8 -*-
"""تبدیل Markdown خروجی مدل AI به HTML پیام ریچ؛ هر متن escape می‌شود و فقط تگ‌های مجاز ساخته می‌شود."""

import html as html_lib
import re

_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_BULLET = re.compile(r"^\s*[-*•]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_HEADING = re.compile(r"^\s*(#{1,6})\s+(.*)$")
_RULE = re.compile(r"^\s*([-*_])\1{2,}\s*$")
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
_CODE = re.compile(r"`([^`\n]+)`")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITALIC = re.compile(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])")


def _esc(text: str) -> str:
    return html_lib.escape(text, quote=False)


def _inline(text: str) -> str:
    codes, links = [], []

    def keep_code(m):
        codes.append(f"<code>{_esc(m.group(1))}</code>")
        return f"\x00C{len(codes) - 1}\x00"

    def keep_link(m):
        url = html_lib.escape(m.group(2), quote=True)
        links.append(f'<a href="{url}">{_esc(m.group(1))}</a>')
        return f"\x00L{len(links) - 1}\x00"

    text = _CODE.sub(keep_code, text)
    text = _LINK.sub(keep_link, text)
    text = _esc(text)
    text = _BOLD.sub(r"<b>\1</b>", text)
    text = _ITALIC.sub(r"<i>\1</i>", text)
    text = re.sub(r"\x00C(\d+)\x00", lambda m: codes[int(m.group(1))], text)
    return re.sub(r"\x00L(\d+)\x00", lambda m: links[int(m.group(1))], text)


def _cells(line: str) -> list:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def markdown_to_rich_html(text: str) -> str:
    lines = (text or "").replace("\r\n", "\n").split("\n")
    out, para, i = [], [], 0

    def flush():
        if para:
            out.append("<p>" + "<br>".join(_inline(p) for p in para) + "</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            flush()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append("<pre>" + _esc("\n".join(code)) + "</pre>")
            continue
        if "|" in line and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]) and "|" in lines[i + 1]:
            flush()
            head = _cells(line)
            i += 2
            body = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                body.append(_cells(lines[i]))
                i += 1
            rows = "<tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr>"
            for r in body:
                r = (r + [""] * len(head))[:len(head)]
                rows += "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>"
            out.append(f"<table>{rows}</table>")
            continue
        m = _HEADING.match(line)
        if m:
            flush()
            level = 2 if len(m.group(1)) <= 2 else 3
            out.append(f"<h{level}>{_inline(m.group(2).strip())}</h{level}>")
            i += 1
            continue
        if _RULE.match(line):
            flush()
            out.append("<hr>")
            i += 1
            continue
        if line.lstrip().startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                quote.append(lines[i].lstrip()[1:].strip())
                i += 1
            out.append("<blockquote>" + "<br>".join(_inline(q) for q in quote) + "</blockquote>")
            continue
        for pattern, tag in ((_BULLET, "ul"), (_NUMBERED, "ol")):
            if pattern.match(line):
                flush()
                items = []
                while i < len(lines) and pattern.match(lines[i]):
                    items.append(pattern.match(lines[i]).group(1))
                    i += 1
                out.append(f"<{tag}>" + "".join(f"<li>{_inline(it)}</li>" for it in items) + f"</{tag}>")
                break
        else:
            if line.strip():
                para.append(line.strip())
            else:
                flush()
            i += 1
    flush()
    return "".join(out)
