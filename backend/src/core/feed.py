"""RSS/Atom parsing. Any DTD is rejected, so no entity is ever defined or expanded."""

from dataclasses import dataclass
from typing import Never
from xml.etree.ElementTree import Element, TreeBuilder
from xml.parsers import expat

MAX_ITEMS = 200

_ATOM = "{http://www.w3.org/2005/Atom}"
_RSS1 = "{http://purl.org/rss/1.0/}"
_RDF_ROOT = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF"


class FeedError(Exception):
    """Carries a classification code only, never feed content."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class FeedItem:
    guid: str
    link: str
    title: str


def _reject_doctype(*_: object) -> Never:
    raise FeedError("dtd_forbidden")


def _qualified(name: str) -> str:
    """Turn expat's "uri}local" into ElementTree's "{uri}local"."""
    return f"{{{name}" if "}" in name else name


def _parse_xml(data: bytes) -> Element:
    builder = TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartDoctypeDeclHandler = _reject_doctype

    def start(name: str, attrs: dict[str, str]) -> None:
        builder.start(_qualified(name), attrs)

    def end(name: str) -> None:
        builder.end(_qualified(name))

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = builder.data
    try:
        parser.Parse(data, True)
    except (expat.ExpatError, LookupError, ValueError) as error:
        # LookupError/ValueError: unknown or unsupported encoding.
        raise FeedError("invalid_xml") from error
    return builder.close()


def _text(element: Element, tag: str) -> str:
    child = element.find(tag)
    return "" if child is None else "".join(child.itertext()).strip()


def _atom_item(entry: Element) -> FeedItem:
    link = ""
    for child in entry.findall(f"{_ATOM}link"):
        if child.get("rel", "alternate") == "alternate":
            link = child.get("href", "").strip()
            break
    return FeedItem(_text(entry, f"{_ATOM}id"), link, _text(entry, f"{_ATOM}title"))


def _rss_item(item: Element, ns: str) -> FeedItem:
    return FeedItem(
        _text(item, f"{ns}guid"), _text(item, f"{ns}link"), _text(item, f"{ns}title")
    )


def parse_feed(data: bytes) -> list[FeedItem]:
    """Return up to MAX_ITEMS entries in document order."""
    root = _parse_xml(data)
    if root.tag == f"{_ATOM}feed":
        return [_atom_item(e) for e in root.findall(f"{_ATOM}entry")[:MAX_ITEMS]]
    if root.tag == "rss":
        return [_rss_item(e, "") for e in root.findall("channel/item")[:MAX_ITEMS]]
    if root.tag == _RDF_ROOT:
        return [_rss_item(e, _RSS1) for e in root.findall(f"{_RSS1}item")[:MAX_ITEMS]]
    raise FeedError("not_feed")
