from api.clientip import client_ip


class Req:
    def __init__(self, peer, xff=None):
        self.client = type("C", (), {"host": peer})() if peer else None
        self.headers = {"x-forwarded-for": xff} if xff else {}


def test_without_a_trusted_proxy_the_direct_peer_is_the_client_and_the_header_is_ignored():
    assert client_ip(Req("10.0.0.9", "6.6.6.6, 7.7.7.7"), trusted_hops=0) == "10.0.0.9"


def test_behind_a_load_balancer_the_client_is_counted_from_the_right_end_of_the_header():
    # Google's load balancer appends "<client as it saw it>, <its own address>": two trusted hops
    assert client_ip(Req("10.0.0.9", "203.0.113.5, 35.191.0.1"), trusted_hops=2) == "203.0.113.5"


def test_a_client_that_forges_the_header_cannot_choose_its_own_address():
    forged = "1.2.3.4, 203.0.113.5, 35.191.0.1"            # the first entry was supplied by the client
    assert client_ip(Req("10.0.0.9", forged), trusted_hops=2) == "203.0.113.5"


def test_a_header_that_is_too_short_falls_back_to_the_peer_and_a_missing_peer_is_unknown():
    assert client_ip(Req("10.0.0.9", "35.191.0.1"), trusted_hops=2) == "10.0.0.9"
    assert client_ip(Req("10.0.0.9"), trusted_hops=2) == "10.0.0.9"
    assert client_ip(Req(None), trusted_hops=0) == "unknown"
