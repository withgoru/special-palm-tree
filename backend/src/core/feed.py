"""RSS/Atom parsing. Any DTD is rejected, so no entity is ever defined or expanded."""

import codecs
import re
from dataclasses import dataclass
from typing import Never
from xml.etree.ElementTree import Element, TreeBuilder
from xml.parsers import expat

MAX_ITEMS = 200
# Bounds on the parsed tree, so that 1 MB of input cannot use much memory. expat
# repeats the namespace URI in every prefixed name.
MAX_NAMESPACE = 256
MAX_ELEMENTS = 50_000
MAX_ATTRIBUTES = 20_000
MAX_DEPTH = 100
MAX_NAME_CHARS = 500_000  # total length of the distinct expanded names

_ATOM = "{http://www.w3.org/2005/Atom}"
_RSS1 = "{http://purl.org/rss/1.0/}"
_RDF_ROOT = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF"
_DC = "{http://purl.org/dc/elements/1.1/}"
_CONTENT = "{http://purl.org/rss/1.0/modules/content/}"

_DECLARED = re.compile(
    rb"(?:\xef\xbb\xbf)?<\?xml\s[^>]{0,100}?\bencoding\s*=\s*"
    rb"[\"']([A-Za-z][A-Za-z0-9._-]{0,40})[\"']"
)
# expat cannot read multi-byte encodings. cp949 is a superset of EUC-KR.
_KOREAN = ("euc_kr", "cp949")


class FeedError(Exception):
    """Carries a classification code only, never feed content."""

    def __init__(self, code: str, retry_after: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        # The raw header of a 429 or 503 response.
        self.retry_after = retry_after


@dataclass(frozen=True)
class FeedItem:
    guid: str
    link: str
    title: str
    # As written in the feed: the summary may hold HTML, the date is unparsed.
    summary: str = ""
    published: str = ""
    title_is_html: bool = False


@dataclass(frozen=True)
class Feed:
    title: str
    items: list[FeedItem]


def _reject_doctype(*_: object) -> Never:
    raise FeedError("dtd_forbidden")


def _qualified(name: str) -> str:
    """Turn expat's "uri}local" into ElementTree's "{uri}local"."""
    return f"{{{name}" if "}" in name else name


def _to_utf8(data: bytes) -> tuple[bytes, str | None]:
    """Transcode a declared Korean encoding. Return the data and an override."""
    declared = _DECLARED.match(data)
    if declared is None:
        return data, None
    try:
        name = codecs.lookup(declared[1].decode("ascii")).name
    except LookupError:
        return data, None
    if name not in _KOREAN:
        return data, None
    try:
        # The override makes expat ignore the declaration that is now wrong.
        return data.decode("cp949").encode("utf-8"), "utf-8"
    except UnicodeDecodeError as error:
        raise FeedError("invalid_xml") from error


def _check_size(data: bytes, encoding: str | None) -> None:
    """Reject a tree that would be too large, before namespaces are expanded."""
    # Without namespace processing a name costs no more than its bytes.
    parser = expat.ParserCreate(encoding)
    parser.StartDoctypeDeclHandler = _reject_doctype
    elements = attributes = depth = 0

    def start(_: str, attrs: dict[str, str]) -> None:
        nonlocal elements, attributes, depth
        elements += 1
        attributes += len(attrs)
        depth += 1
        if (
            elements > MAX_ELEMENTS
            or attributes > MAX_ATTRIBUTES
            or depth > MAX_DEPTH
            or any(
                len(value) > MAX_NAMESPACE
                for name, value in attrs.items()
                if name == "xmlns" or name.startswith("xmlns:")
            )
        ):
            raise FeedError("invalid_xml")

    def end(_: str) -> None:
        nonlocal depth
        depth -= 1

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(data, True)


def _build(data: bytes, encoding: str | None) -> Element:
    builder = TreeBuilder()
    parser = expat.ParserCreate(encoding, namespace_separator="}")
    parser.StartDoctypeDeclHandler = _reject_doctype
    # One string per distinct name: every element would otherwise get its own.
    names: dict[str, str] = {}
    name_chars = 0

    def qualified(name: str) -> str:
        nonlocal name_chars
        known = names.get(name)
        if known is None:
            name_chars += len(name)
            if name_chars > MAX_NAME_CHARS:
                raise FeedError("invalid_xml")
            known = names[name] = _qualified(name)
        return known

    def start(name: str, attrs: dict[str, str]) -> None:
        for key in attrs:
            qualified(key)
        builder.start(qualified(name), attrs)

    def end(name: str) -> None:
        builder.end(qualified(name))

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = builder.data
    parser.Parse(data, True)
    return builder.close()


def _parse_xml(data: bytes) -> Element:
    data, encoding = _to_utf8(data)
    try:
        _check_size(data, encoding)
        return _build(data, encoding)
    except (expat.ExpatError, LookupError, ValueError) as error:
        # LookupError/ValueError: unknown or unsupported encoding.
        raise FeedError("invalid_xml") from error


def _text(element: Element, tag: str) -> str:
    child = element.find(tag)
    return "" if child is None else "".join(child.itertext()).strip()


def _first_text(element: Element, *tags: str) -> str:
    return next((text for tag in tags if (text := _text(element, tag))), "")


def _atom_item(entry: Element) -> FeedItem:
    link = ""
    for child in entry.findall(f"{_ATOM}link"):
        if child.get("rel", "alternate") == "alternate":
            link = child.get("href", "").strip()
            break
    title = entry.find(f"{_ATOM}title")
    return FeedItem(
        _text(entry, f"{_ATOM}id"),
        link,
        _text(entry, f"{_ATOM}title"),
        _first_text(entry, f"{_ATOM}summary", f"{_ATOM}content"),
        _first_text(entry, f"{_ATOM}published", f"{_ATOM}updated"),
        title is not None and title.get("type") == "html",
    )


def _rss_item(item: Element, ns: str) -> FeedItem:
    return FeedItem(
        _text(item, f"{ns}guid"),
        _text(item, f"{ns}link"),
        _text(item, f"{ns}title"),
        _first_text(item, f"{ns}description", f"{_CONTENT}encoded"),
        _first_text(item, f"{ns}pubDate", f"{_DC}date"),
    )


def read_feed(data: bytes) -> Feed:
    """The feed's title and up to MAX_ITEMS entries in document order."""
    root = _parse_xml(data)
    if root.tag == f"{_ATOM}feed":
        items = [_atom_item(e) for e in root.findall(f"{_ATOM}entry")[:MAX_ITEMS]]
        return Feed(_text(root, f"{_ATOM}title"), items)
    if root.tag == "rss":
        items = [_rss_item(e, "") for e in root.findall("channel/item")[:MAX_ITEMS]]
        return Feed(_text(root, "channel/title"), items)
    if root.tag == _RDF_ROOT:
        items = [_rss_item(e, _RSS1) for e in root.findall(f"{_RSS1}item")[:MAX_ITEMS]]
        return Feed(_text(root, f"{_RSS1}channel/{_RSS1}title"), items)
    raise FeedError("not_feed")


def parse_feed(data: bytes) -> list[FeedItem]:
    """Return up to MAX_ITEMS entries in document order."""
    return read_feed(data).items
