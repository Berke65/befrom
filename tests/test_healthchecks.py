"""Healthchecks adresi boşsa ağ çağrısı yapılmaz."""

from src.notify.healthchecks import ping_url


def test_blank_url_does_not_call_the_network(monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise AssertionError("istek olmamalı")

    monkeypatch.setattr("src.notify.healthchecks.requests.get", fail)
    ping_url("", "start")
    ping_url(None, "fail")


def test_events_use_start_bare_and_fail_paths(monkeypatch) -> None:
    seen: list[str] = []

    class Response:
        def raise_for_status(self) -> None:
            return None

    def fake_get(url, timeout):
        seen.append(url)
        assert timeout == 10
        return Response()

    monkeypatch.setattr("src.notify.healthchecks.requests.get", fake_get)
    ping_url("https://hc.example/abc/", "start")
    ping_url("https://hc.example/abc", "success")
    ping_url("https://hc.example/abc", "fail")
    assert seen == [
        "https://hc.example/abc/start",
        "https://hc.example/abc",
        "https://hc.example/abc/fail",
    ]
