"""Ask it live, limits (config/ask.toml [limits], [client_ip]; D42): who may ask and what it may cost. No network."""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from deploy.ask.limits import Limits, Refusal, client_ip

ROOT = Path(__file__).resolve().parents[1]
CFG = tomllib.loads((ROOT / "config" / "ask.toml").read_text(encoding="utf-8"))
CDN_EDGE, VISITOR, OTHER = "104.16.5.5", "203.0.113.7", "198.51.100.9"


class Clock:
    def __init__(self, at: float = 1_796_400_000.0):
        self.at = at

    def __call__(self) -> float:
        return self.at


@pytest.fixture
def limits(tmp_path):
    clock = Clock()
    made = Limits(dict(CFG["limits"]), tmp_path / "usage.json", tmp_path / "STOP", now=clock)
    made.clock = clock
    return made


def ask(limits: Limits, ip: str, times: int = 1) -> Refusal | None:
    refusal = None
    for _ in range(times):
        refusal = limits.check(ip)
        if refusal is None:
            limits.admit(ip)
    return refusal


def test_cdn_header_counts_only_when_the_proxy_saw_the_cdn():
    cfg = CFG["client_ip"]
    via_cdn = {"x-forwarded-for": f"10.9.9.9, {CDN_EDGE}", "cf-connecting-ip": VISITOR}
    assert client_ip(via_cdn, "172.18.0.2", cfg) == VISITOR
    # Somebody calls the origin directly and writes the header themselves: it is ignored.
    forged = {"x-forwarded-for": OTHER, "cf-connecting-ip": VISITOR}
    assert client_ip(forged, "172.18.0.2", cfg) == OTHER
    assert client_ip({"x-forwarded-for": CDN_EDGE, "cf-connecting-ip": "not an address"}, "172.18.0.2", cfg) == CDN_EDGE
    assert client_ip({}, "172.18.0.2", cfg) == "172.18.0.2"
    assert client_ip({"x-forwarded-for": "2606:4700::1", "cf-connecting-ip": "2001:db8::7"}, "x", cfg) == "2001:db8::7"


def test_a_visitor_gets_the_configured_number_an_hour_then_waits(limits):
    per_hour = CFG["limits"]["per_ip_per_hour"]
    assert ask(limits, VISITOR, per_hour) is None
    refusal = limits.check(VISITOR)
    assert refusal.reason == "visitor" and 0 < refusal.retry_after_s <= 3601
    assert limits.check(OTHER) is None  # another visitor is not affected
    limits.clock.at += 3601
    assert limits.check(VISITOR) is None
    assert limits.remaining(VISITOR)["visitor"] == per_hour


def test_everybody_together_stops_at_the_daily_number_and_reopens_next_utc_day(limits):
    per_day = CFG["limits"]["per_day"]
    for n in range(per_day):
        assert ask(limits, f"203.0.113.{n % 250}") is None
    assert limits.check("192.0.2.1").reason == "day"
    limits.clock.at += 86_400
    assert limits.check("192.0.2.1") is None


def test_the_budget_closes_asking_before_it_is_overspent(limits):
    total, reserve = CFG["limits"]["usd_total"], CFG["limits"]["usd_per_run"]
    limits.spend(total - reserve - 0.01)
    assert limits.check(VISITOR) is None
    limits.spend(0.02)
    assert limits.check(VISITOR).reason == "budget"
    assert limits.remaining(VISITOR)["budget"] is False


def test_a_run_without_a_price_is_charged_the_per_run_cap(limits):
    limits.spend(None)
    assert limits.usd_left() == pytest.approx(CFG["limits"]["usd_total"] - CFG["limits"]["usd_per_run"])


def test_the_stop_file_and_the_switch_close_asking(limits, tmp_path):
    (tmp_path / "STOP").write_text("")
    assert limits.check(VISITOR).reason == "closed" and limits.remaining(VISITOR)["open"] is False
    (tmp_path / "STOP").unlink()
    assert limits.check(VISITOR) is None
    off = Limits(dict(CFG["limits"]), tmp_path / "usage.json", tmp_path / "STOP", enabled=False)
    assert off.check(VISITOR).reason == "closed"


def test_counters_survive_a_restart_and_no_address_is_written(limits, tmp_path):
    ask(limits, VISITOR, 2)
    limits.spend(0.25)
    text = (tmp_path / "usage.json").read_text(encoding="utf-8")
    assert VISITOR not in text
    again = Limits(dict(CFG["limits"]), tmp_path / "usage.json", tmp_path / "STOP", now=limits.clock)
    assert again.remaining(VISITOR)["visitor"] == CFG["limits"]["per_ip_per_hour"] - 2
    assert again.state["usd_spent"] == pytest.approx(0.25) and json.loads(text)["runs_total"] == 2


def test_an_unreadable_counter_file_does_not_reopen_the_budget(tmp_path):
    (tmp_path / "usage.json").write_text("{not json")
    broken = Limits(dict(CFG["limits"]), tmp_path / "usage.json", tmp_path / "STOP")
    assert broken.check(VISITOR).reason == "budget"


def test_configured_limits_are_the_agreed_ones_and_make_sense():
    lim = CFG["limits"]
    assert (lim["per_ip_per_hour"], lim["per_day"], lim["usd_total"]) == (5, 60, 15.0)
    assert 0 < lim["usd_per_run"] < lim["usd_total"] and lim["queue_max"] >= 1
    assert 0 < lim["question_min_chars"] < lim["question_max_chars"] <= 1000
    assert lim["long_poll_s"] < 100  # the CDN ends a request that is silent for 100 s


def test_one_ipv6_connection_is_one_visitor_whatever_address_it_picks(limits):
    per_hour = CFG["limits"]["per_ip_per_hour"]
    for n in range(per_hour):
        assert ask(limits, f"2001:db8:aa:bb::{n + 1:x}") is None
    assert limits.check("2001:db8:aa:bb:ffff::9").reason == "visitor"   # same /64
    assert limits.check("2001:db8:aa:cc::1") is None                    # another /64
