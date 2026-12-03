from todo_manager.web.addresses import Candidate, build_candidates, default_url, discover, host_of, is_loopback


def urls(candidates):
    return [c.url for c in candidates]


def test_is_loopback():
    for host in ("localhost", "127.0.0.1", "127.1.2.3", "::1", "[::1]", "LOCALHOST"):
        assert is_loopback(host)
    for host in ("192.168.1.5", "example.com", "100.64.0.1", ""):
        assert not is_loopback(host)


def test_host_of():
    assert host_of("http://192.168.1.5:8765") == "192.168.1.5"
    assert host_of("https://todo.example.com") == "todo.example.com"


def test_build_candidates_order_and_dedupe():
    result = build_candidates(
        public_url="https://todo.example.com/",
        browser_url="http://192.168.1.5:8765",
        port=8765,
        ips=["192.168.1.5", "10.0.0.2"],
        hostname="mybox",
        tailscale_ip="100.64.0.9",
        tailscale_dns="mybox.tail1234.ts.net",
    )

    assert urls(result) == [
        "https://todo.example.com",
        "http://192.168.1.5:8765",
        "http://10.0.0.2:8765",
        "http://mybox:8765",
        "http://100.64.0.9:8765",
        "http://mybox.tail1234.ts.net:8765",
    ]
    assert result[0].label.startswith("Public URL")
    assert "Tailscale" in result[-1].label


def test_build_candidates_without_optional_parts():
    result = build_candidates(
        public_url=None, browser_url="http://127.0.0.1:8765", port=8765,
        ips=[], hostname="", tailscale_ip=None, tailscale_dns=None,
    )

    assert urls(result) == ["http://127.0.0.1:8765"]


def test_default_prefers_public_url_then_browser_then_first_non_loopback():
    cands = build_candidates(
        public_url=None, browser_url="http://192.168.1.5:8765", port=8765,
        ips=["10.0.0.2"], hostname="", tailscale_ip=None, tailscale_dns=None,
    )
    assert default_url(cands, None, "http://192.168.1.5:8765") == "http://192.168.1.5:8765"
    assert default_url(cands, "https://pub.example.com/", "http://192.168.1.5:8765") == "https://pub.example.com"

    loop = build_candidates(
        public_url=None, browser_url="http://localhost:8765", port=8765,
        ips=["10.0.0.2"], hostname="", tailscale_ip=None, tailscale_dns=None,
    )
    assert default_url(loop, None, "http://localhost:8765") == "http://10.0.0.2:8765"

    only_loop = build_candidates(
        public_url=None, browser_url="http://localhost:8765", port=8765,
        ips=[], hostname="", tailscale_ip=None, tailscale_dns=None,
    )
    assert default_url(only_loop, None, "http://localhost:8765") == "http://localhost:8765"


def test_discover_never_raises_and_returns_the_browser_address():
    result = discover(None, "http://testserver", 8765)

    assert Candidate("This browser's address", "http://testserver") in result
    assert all(c.url.startswith(("http://", "https://")) for c in result)
