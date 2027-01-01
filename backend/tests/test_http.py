"""The SSRF-safe fetch. Addresses are faked at the TCP dialer only, so the address
check itself runs as in production."""

import asyncio
import gzip
import ssl
import threading
import time
from collections.abc import Iterable, Iterator
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast

import httpcore
import pytest
import trustme

from adapters import http
from adapters.http import Resolve, fetch_bytes, fetch_page, parse_url, resolve_host
from core.feed import FeedError
from core.fetch import MAX_BYTES, Stopped, is_allowed, is_public_address

PUBLIC = "93.184.216.34"
PUBLIC_V6 = "2606:2800:220:1::1"

BLOCKED = [
    "127.0.0.1",
    "127.8.8.8",
    "10.0.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "169.254.169.254",
    "100.64.0.1",
    "224.0.0.1",
    "239.255.255.250",
    "0.0.0.0",  # noqa: S104
    "240.0.0.1",
    "255.255.255.255",
    "192.0.2.1",
    "198.18.0.1",
    "192.88.99.1",
    "::1",
    "::",
    "fe80::1",
    "fe80::1%eth0",
    "fc00::1",
    "fd20:ce::254",
    "ff02::1",
    "ff0e::1",
    "2001:db8::1",
    "::ffff:127.0.0.1",
    "::ffff:169.254.169.254",
    f"::ffff:{PUBLIC}",
    "::127.0.0.1",
    "64:ff9b::a9fe:a9fe",
    "64:ff9b:1::1",
    "2002:7f00:1::1",
    "2002:a9fe:a9fe::1",
    "2001:0:4136:e378:8000:63bf:3fff:fdd2",
    "not-an-address",
]


class Handler(BaseHTTPRequestHandler):
    seen: list[tuple[str, str, str]] = []

    def do_GET(self) -> None:
        self.seen.append(
            (self.path, self.headers["Host"], self.headers["Accept-Encoding"])
        )
        status, headers, body = 200, {}, b"hello"
        redirects = {
            "/redirect": "/",
            "/elsewhere": "http://stopped.test/post",
            "/metadata": "http://169.254.169.254/latest",
            "/internal": "http://internal.test/",
            "/loop": "/loop",
        }
        if self.path in redirects:
            status, headers, body = 302, {"Location": redirects[self.path]}, b""
        elif self.path == "/conditional":
            headers = {"ETag": '"v1"', "Last-Modified": "yesterday"}
            if self.headers["If-None-Match"] == '"v1"':
                status, body = 304, b""
        elif self.path == "/limited":
            status, headers, body = 429, {"Retry-After": "60"}, b""
        elif self.path == "/typed":
            headers = {"Content-Type": "text/html; charset=euc-kr"}
        elif self.path == "/gzip":
            headers, body = {"Content-Encoding": "gzip"}, gzip.compress(b"x" * 10)
        elif self.path == "/big":
            body = b"x" * (MAX_BYTES + 1)
        elif self.path == "/slow":
            body = b"x" * 100
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.path == "/slow":
            # Each byte arrives quickly, but the whole body takes too long.
            for byte in body:
                self.wfile.write(bytes([byte]))
                time.sleep(0.05)
        else:
            self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: object, client_address: object) -> None:
        pass  # The client hangs up early on purpose.


def serve(server: Server) -> Iterator[int]:
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture
def port() -> Iterator[int]:
    Handler.seen = []
    yield from serve(Server(("127.0.0.1", 0), Handler))


class Dialer(httpcore.AsyncNetworkBackend):
    """Records the address it is asked for, then connects to the local server."""

    def __init__(self, port: int, unreachable: tuple[str, ...] = ()) -> None:
        self.port = port
        self.unreachable = unreachable
        self.calls: list[tuple[str, int]] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.calls.append((host, port))
        if host in self.unreachable:
            raise httpcore.ConnectError
        local = cast(httpcore.AsyncNetworkBackend, httpcore.AnyIOBackend())
        return await local.connect_tcp("127.0.0.1", self.port)


def answers(*results: list[str]) -> Resolve:
    """Return the next result on each call, repeating the last one."""
    queue = list(results)

    async def resolve(host: str, port: int) -> list[str]:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return resolve


def get(url: str, dialer: Dialer, resolve: Resolve | None = None) -> bytes:
    return asyncio.run(
        fetch_bytes(url, resolve=resolve or answers([PUBLIC]), dial=dialer)
    )


def code_of(url: str, dialer: Dialer, resolve: Resolve | None = None) -> str:
    with pytest.raises(FeedError) as error:
        get(url, dialer, resolve)
    return error.value.code


@pytest.mark.parametrize("address", BLOCKED)
def test_blocked_address(address: str, port: int) -> None:
    assert not is_public_address(address)
    dialer = Dialer(port)

    # Alone or next to a public address: nothing is connected.
    for result in ([address], [PUBLIC, address]):
        assert code_of("http://feed.test/", dialer, answers(result)) == "blocked_url"
    assert dialer.calls == []


@pytest.mark.parametrize("address", [PUBLIC, "8.8.8.8", PUBLIC_V6])
def test_public_address(address: str) -> None:
    assert is_public_address(address)


def test_connects_to_the_checked_address(
    port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("http_proxy", "HTTP_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    dialer = Dialer(port)

    assert get("http://Feed.Test./a b?q=1#f", dialer) == b"hello"
    assert dialer.calls == [(PUBLIC, 80)]
    assert Handler.seen == [("/a%20b?q=1", "feed.test", "identity")]


def test_tries_the_next_checked_address(port: int) -> None:
    dialer = Dialer(port, unreachable=(PUBLIC_V6,))

    assert get("http://feed.test/", dialer, answers([PUBLIC_V6, PUBLIC])) == b"hello"
    assert dialer.calls == [(PUBLIC_V6, 80), (PUBLIC, 80)]


def test_every_hop_is_resolved_and_checked_again(port: int) -> None:
    dialer = Dialer(port)

    # DNS rebinding: the same name turns private after the first answer.
    resolve = answers([PUBLIC], ["127.0.0.1"])

    assert code_of("http://feed.test/redirect", dialer, resolve) == "blocked_url"
    assert dialer.calls == [(PUBLIC, 80)]


def test_follows_a_redirect(port: int) -> None:
    assert get("http://feed.test/redirect", Dialer(port)) == b"hello"


@pytest.mark.parametrize("path", ["/metadata", "/internal"])
def test_redirect_to_a_private_target(path: str, port: int) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return ["10.0.0.1"] if host == "internal.test" else [PUBLIC]

    dialer = Dialer(port)

    assert code_of(f"http://feed.test{path}", dialer, resolve) == "blocked_url"
    assert dialer.calls == [(PUBLIC, 80)]


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/loop", "too_many_redirects"),
        ("/gzip", "unsupported_encoding"),
        ("/big", "too_large"),
    ],
)
def test_response_limits(path: str, code: str, port: int) -> None:
    assert code_of(f"http://feed.test{path}", Dialer(port)) == code


def test_timeout_covers_the_body(port: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http, "TIMEOUT_SECONDS", 0.3)

    assert code_of("http://feed.test/slow", Dialer(port)) == "timeout"


def test_timeout_covers_dns(port: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http, "TIMEOUT_SECONDS", 0.1)

    async def resolve(host: str, port: int) -> list[str]:
        await asyncio.sleep(5)
        return [PUBLIC]

    assert code_of("http://feed.test/", Dialer(port), resolve) == "timeout"


def test_system_resolver_gives_blocked_addresses_for_localhost() -> None:
    addresses = asyncio.run(resolve_host("localhost", 80))

    assert addresses
    assert not any(map(is_public_address, addresses))


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/",
        "file:///etc/passwd",
        "http://example.com:8080/",
        "http://example.com:0/",
        "http://example.com:99999/",
        "http://user@example.com/",
        "http://@example.com/",
        "http://example.com\\@127.0.0.1/",
        "http://exa\tmple.com/",
        "http://exa%6dple.com/",
        "http://localhost./",
        "http://2130706433/",
        "http://0x7f.1/",
        "http://127.1/",
        "http://127.0.0.1./",
        "http://\uff11\uff12\uff17.0.0.1/",
        "http://[::1]/",
        "http://[::ffff:8.8.8.8]/",
        "http://own.example/",
        "http://OWN.example./",
        "https://www.own.example/",
    ],
)
def test_blocked_url(url: str, port: int) -> None:
    dialer = Dialer(port)

    with pytest.raises(FeedError) as error:
        asyncio.run(
            fetch_bytes(
                url,
                service_domain="Own.Example",
                resolve=answers([PUBLIC]),
                dial=dialer,
            )
        )

    assert error.value.code == "blocked_url"
    assert dialer.calls == []


def test_parse_url_encodes_an_international_name() -> None:
    url = parse_url("https://bücher.example/ü", None, "own.example")

    assert is_allowed(url)
    assert url.href == "https://xn--bcher-kva.example/%C3%BC"


def test_tls_uses_the_original_name() -> None:
    ca = trustme.CA()
    server_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ca.issue_cert("feed.test").configure_cert(server_context)  # pyright: ignore[reportUnknownMemberType]
    names: list[str | None] = []

    def record(_: object, name: str | None, __: object) -> None:
        names.append(name)

    server_context.sni_callback = record
    client_context = ssl.create_default_context()
    ca.configure_trust(client_context)  # pyright: ignore[reportUnknownMemberType]

    Handler.seen = []
    server = Server(("127.0.0.1", 0), Handler)
    server.socket = server_context.wrap_socket(server.socket, server_side=True)
    for port in serve(server):
        dialer = Dialer(port)

        def fetch(url: str, dialer: Dialer = dialer) -> bytes:
            return asyncio.run(
                fetch_bytes(
                    url,
                    resolve=answers([PUBLIC]),
                    dial=dialer,
                    ssl_context=client_context,
                )
            )

        assert fetch("https://feed.test/") == b"hello"
        # The certificate is verified against the name, not skipped.
        with pytest.raises(httpcore.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
            fetch("https://other.test/")
        assert dialer.calls == [(PUBLIC, 443)] * 2
        assert names == ["feed.test", "other.test"]
        assert Handler.seen == [("/", "feed.test", "identity")]


@pytest.mark.parametrize("path", ["/a;id=7?x=1", "/a;b/c;d", "/p?q=1;2&r=%3B"])
def test_path_and_query_reach_the_server_unchanged(port: int, path: str) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return [PUBLIC]

    asyncio.run(
        fetch_bytes(f"http://feed.test{path}", resolve=resolve, dial=Dialer(port))
    )
    assert Handler.seen == [(path, "feed.test", "identity")]


def test_conditional_request(port: int) -> None:
    fetch = partial(http.fetch_page, resolve=answers([PUBLIC]), dial=Dialer(port))
    url = "http://feed.test/conditional"

    first = asyncio.run(fetch(url))
    again = asyncio.run(fetch(url, etag=first.etag))

    assert (first.etag, first.last_modified) == ('"v1"', "yesterday")
    assert (first.not_modified, first.body) == (False, b"hello")
    assert (again.not_modified, again.body) == (True, b"")


def test_reports_retry_after(port: int) -> None:
    fetch = partial(http.fetch_page, resolve=answers([PUBLIC]), dial=Dialer(port))

    with pytest.raises(FeedError) as error:
        asyncio.run(fetch("http://feed.test/limited"))

    assert (error.value.code, error.value.retry_after) == ("http_429", "60")


def test_reports_the_content_type_after_redirects(port: int) -> None:
    fetch = partial(http.fetch_page, resolve=answers([PUBLIC]), dial=Dialer(port))

    typed = asyncio.run(fetch("http://feed.test/typed"))
    plain = asyncio.run(fetch("http://feed.test/redirect"))

    assert typed.content_type == "text/html; charset=euc-kr"
    assert plain.content_type is None


def test_a_stopped_redirect_target_is_not_requested(port: int) -> None:
    dialer = Dialer(port)

    with pytest.raises(Stopped) as error:
        asyncio.run(
            fetch_page(
                "http://feed.test/elsewhere",
                stop=lambda url: url.host == "stopped.test",
                resolve=answers([PUBLIC]),
                dial=dialer,
            )
        )

    assert error.value.url == "http://stopped.test/post"
    assert str(error.value) == "not_read"
    assert [path for path, _, _ in Handler.seen] == ["/elsewhere"]
    assert dialer.calls == [(PUBLIC, 80)]


def test_head_only_cuts_a_big_body(port: int) -> None:
    page = asyncio.run(
        fetch_page(
            "http://feed.test/big",
            head_only=True,
            resolve=answers([PUBLIC]),
            dial=Dialer(port),
        )
    )

    assert len(page.body) == MAX_BYTES
