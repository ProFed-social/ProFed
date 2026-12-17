# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from markdown_it import MarkdownIt
from markdownify import MarkdownConverter

from profed.sanitize import sanitize_html


def html_of(markdown: str) -> str:
    return sanitize_html(MarkdownIt("commonmark", {"html": True}).render(markdown)).strip() if markdown else ""


def markdown_of(html: str) -> str:
    def linked(text: str, href, title) -> str:
        def target() -> str:
            return f"<{href}>" if any(character in href for character in " ()") else href

        def titled() -> str:
            return " \"" + title.replace("\"", "\\\"") + "\"" if title else ""

        return (f"{text[:len(text) - len(text.lstrip())]}[{text.strip()}]({target()}{titled()})"
                f"{text[len(text.rstrip()):]}"
                if href and text.strip() else
                text)

    class Converter(MarkdownConverter):
        def kept(self, element, text, parent_tags):
            return str(element)

        def convert_a(self, element, text, parent_tags):
            return (self.kept(element, text, parent_tags)
                    if element.get("class") or element.get("translate") else
                    linked(text, element.get("href"), element.get("title")))

        convert_abbr = convert_span = convert_u = convert_sub = convert_sup = convert_small = convert_del = kept

    return Converter(heading_style="ATX", bullets="-").convert(html).strip() if html else ""

