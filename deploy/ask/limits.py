"""Who may ask, and what it may cost (config/ask.toml [limits], [client_ip]).

State is one small JSON file in the service's state folder: money spent, runs per UTC day, and for each visitor the times
of their runs in the last hour. A visitor is a salted hash of their address; the address itself is never written.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

HOUR_S = 3600
DAYS_KEPT = 14


@dataclass
class Refusal:
    """Why a question is not accepted. `reason` is a key the page has words for; `retry_after_s` when waiting helps."""
    reason: str  # closed | budget | day | visitor
    retry_after_s: int | None = None


def client_ip(headers: Mapping[str, str], peer: str, cfg: dict) -> str:
    """The visitor's address. The reverse proxy appends the address it saw to X-Forwarded-For; the CDN's own header is
    believed only when that address belongs to the CDN."""
    hop = (headers.get("x-forwarded-for") or "").split(",")[-1].strip() or peer
    claimed = (headers.get(cfg["header"]) or "").strip()
    if claimed and _is_address(claimed) and _in_ranges(hop, cfg["trusted_proxies"]):
        return claimed
    return hop


def _is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def _in_ranges(address: str, ranges: list[str]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip.version == net.version and ip in net for net in (ipaddress.ip_network(r) for r in ranges))


class Limits:
    def __init__(self, cfg: dict, state_file: Path, stop_file: Path, enabled: bool = True,
                 now: Callable[[], float] = time.time):
        self.cfg, self.path, self.stop_file, self.enabled, self.now = cfg, state_file, stop_file, enabled, now
        self.state = self._load()

    def _load(self) -> dict:
        state = {"salt": secrets.token_hex(16), "usd_spent": 0.0, "runs_total": 0, "days": {}, "visitors": {}}
        if self.path.is_file():
            try:
                state.update(json.loads(self.path.read_text(encoding="utf-8")))
            except ValueError:
                # An unreadable counter file must not reopen a spent budget: start closed until someone looks.
                state["usd_spent"] = float(self.cfg["usd_total"])
        return state

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self.state, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def _visitor(self, ip: str) -> str:
        """One bucket per IPv4 address and per IPv6 /64 (a single home or phone connection owns a whole /64)."""
        try:
            address = ipaddress.ip_address(ip)
            if isinstance(address, ipaddress.IPv6Address) and not address.ipv4_mapped:
                ip = str(ipaddress.ip_network(f"{address}/64", strict=False).network_address)
        except ValueError:
            pass
        return hashlib.sha256((self.state["salt"] + ip).encode()).hexdigest()[:20]

    def _today(self) -> str:
        return datetime.fromtimestamp(self.now(), timezone.utc).strftime("%Y-%m-%d")

    def _recent(self, ip: str) -> list[float]:
        cutoff = self.now() - HOUR_S
        return [t for t in self.state["visitors"].get(self._visitor(ip), []) if t > cutoff]

    def open(self) -> bool:
        return self.enabled and not self.stop_file.exists()

    def usd_left(self) -> float:
        return round(float(self.cfg["usd_total"]) - float(self.state["usd_spent"]), 4)

    def check(self, ip: str) -> Refusal | None:
        """None when this visitor may ask now."""
        if not self.open():
            return Refusal("closed")
        if self.usd_left() < float(self.cfg["usd_per_run"]):
            return Refusal("budget")
        if self.state["days"].get(self._today(), 0) >= int(self.cfg["per_day"]):
            return Refusal("day")
        recent = self._recent(ip)
        if len(recent) >= int(self.cfg["per_ip_per_hour"]):
            return Refusal("visitor", max(1, int(min(recent) + HOUR_S - self.now()) + 1))
        return None

    def admit(self, ip: str) -> None:
        """Count one accepted question for this visitor and for today."""
        key, today = self._visitor(ip), self._today()
        cutoff = self.now() - HOUR_S
        visitors = {k: [t for t in v if t > cutoff] for k, v in self.state["visitors"].items()}
        visitors = {k: v for k, v in visitors.items() if v}
        visitors.setdefault(key, []).append(self.now())
        days = dict(sorted(self.state["days"].items())[-DAYS_KEPT:])
        days[today] = days.get(today, 0) + 1
        self.state.update(visitors=visitors, days=days, runs_total=int(self.state["runs_total"]) + 1)
        self._save()

    def spend(self, usd: float | None) -> None:
        """Add a finished run's cost. A run without a price (a model missing from the price list) is charged the
        per-run cap."""
        cost = float(self.cfg["usd_per_run"]) if usd is None else float(usd)
        self.state["usd_spent"] = round(float(self.state["usd_spent"]) + cost, 6)
        self._save()

    def remaining(self, ip: str) -> dict:
        return {"open": self.open(), "budget": self.usd_left() >= float(self.cfg["usd_per_run"]),
                "visitor": max(0, int(self.cfg["per_ip_per_hour"]) - len(self._recent(ip))),
                "day": max(0, int(self.cfg["per_day"]) - self.state["days"].get(self._today(), 0))}
