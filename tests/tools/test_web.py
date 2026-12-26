import socket
import urllib.request

import pytest

from cornet.tools import web

PRIVATE = [
    "http://localhost/",
    "http://127.0.0.1:8080/admin",
    "http://[::1]/",
    "http://192.168.1.5/",
    "http://10.0.0.2/",
    "http://100.64.1.1/",                       # Tailscale / carrier-grade NAT
    "http://169.254.169.254/latest/meta-data/",  # cloud metadata service
    "http://0x7f.1/",                           # 127.0.0.1 written in hex
    "http://2130706433/",                       # 127.0.0.1 written as one number
]


@pytest.mark.parametrize("url", PRIVATE)
def test_private_addresses_are_refused(url):
    with pytest.raises(web.NotAllowed):
        web.require_public(url)
    assert "private network" in web.read_page(url) or "could not find" in web.read_page(url)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)", "http://"])
def test_only_web_addresses_are_read(url):
    with pytest.raises(web.NotAllowed):
        web.require_public(url)


def test_a_public_address_is_allowed(monkeypatch):
    public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda host, port: public)
    web.require_public("https://example.com/article")  # raises nothing


def test_a_name_that_resolves_to_a_private_address_is_refused(monkeypatch):
    # The usual trick: a public-looking name whose DNS points inside.
    inside = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.0.10", 0))]
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda host, port: inside)
    with pytest.raises(web.NotAllowed):
        web.require_public("https://totally-public.example/")


def test_every_redirect_hop_is_checked():
    handler = web._PublicOnly()
    request = urllib.request.Request("https://example.com/")
    with pytest.raises(web.NotAllowed):
        handler.redirect_request(request, None, 302, "Found", {}, "http://169.254.169.254/latest/meta-data/")




def test_search_uses_the_metasearch_and_a_repeated_question_is_answered_from_the_last_results(monkeypatch):
    web._cache.clear()
    asked = []
    monkeypatch.setattr(web, "_reserve_slot", lambda: None)
    monkeypatch.setattr(web, "_query_once", lambda q: asked.append(q) or [{"title": "Other", "href": "https://example.org/o", "body": "from the metasearch"}])
    text = web.search("hamilton boulton price", "the official retail price in dollars")
    assert text.startswith(web.NOTICE) and "<https://example.org/o>" in text and "from the metasearch" in text
    assert web.search("Hamilton Boulton price") == text and asked == ["hamilton boulton price"]
    web._cache.clear()
