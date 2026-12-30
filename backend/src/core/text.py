"""Feed HTML to plain text."""

from html.parser import HTMLParser

# Bounds the parser's work: only the first few hundred characters are ever shown.
MAX_HTML = 20_000
_SKIPPED = ("script", "style")
_BREAKS = ("br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6")


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED:
            self.skipping += 1
        elif tag in _BREAKS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED:
            self.skipping = max(self.skipping - 1, 0)
        elif tag in _BREAKS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.skipping:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """Tags removed, entities decoded, whitespace collapsed."""
    parser = _Text()
    parser.feed(html[:MAX_HTML])
    parser.close()
    return " ".join("".join(parser.parts).split())
