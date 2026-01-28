#!/usr/bin/env python3
"""KRunner DBus runner for subnetting calculations."""

from __future__ import annotations

import configparser
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import json
from typing import Dict, List, Optional, Tuple

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop

try:
    from gi.repository import GLib
except Exception:  # pragma: no cover - fallback for older distros
    import gobject as GLib

DBUS_INTERFACE = "org.kde.krunner1"
SERVICE_NAME = os.environ.get("KRUNNER_SUBNETTING_SERVICE", "org.kde.krunner.subnetting")
OBJECT_PATH = os.environ.get("KRUNNER_SUBNETTING_PATH", "/SubnettingRunner")
CONFIG_PATH = os.path.expanduser("~/.config/krunner-subnetting.ini")
DEFAULT_KEYWORD = "subnet"
RUNNER_ID = "subnetting"
CACHE_PATH = os.path.expanduser("~/.cache/krunner-subnetting-values.json")


class SubnettingRunner(dbus.service.Object):
    def __init__(self, bus: dbus.Bus, object_path: str) -> None:
        super().__init__(bus, object_path)
        self._last_values: Dict[str, str] = {}
        self._activation_token: Optional[str] = None
        self.keywords = self._load_keywords()
        self.primary_keyword = self.keywords[0] if self.keywords else DEFAULT_KEYWORD

    def _load_keywords(self) -> List[str]:
        env_keyword = os.environ.get("KRUNNER_SUBNETTING_KEYWORD")
        if env_keyword:
            return self._split_keywords(env_keyword)

        krunner_keywords = self._read_krunner_trigger_words()
        if krunner_keywords:
            return krunner_keywords

        config = configparser.ConfigParser()
        if os.path.exists(CONFIG_PATH):
            config.read(CONFIG_PATH)
            if config.has_option("subnetting", "keyword"):
                return self._split_keywords(config.get("subnetting", "keyword"))

        return [DEFAULT_KEYWORD]

    @staticmethod
    def _normalize_keyword(keyword: str) -> str:
        normalized = keyword.strip()
        if normalized.endswith(":"):
            normalized = normalized[:-1].strip()
        return normalized or DEFAULT_KEYWORD

    def _split_keywords(self, raw: str) -> List[str]:
        parts = re.split(r"[,;\t\s]+", raw.strip())
        keywords = []
        for part in parts:
            normalized = self._normalize_keyword(part)
            if normalized:
                keywords.append(normalized)
        return keywords or [DEFAULT_KEYWORD]

    def _read_krunner_trigger_words(self) -> List[str]:
        command = [
            "kreadconfig6",
            "--file",
            "krunnerrc",
            "--group",
            "Runners",
            "--group",
            RUNNER_ID,
        ]

        for key in ("TriggerWords", "triggerWords"):
            try:
                result = subprocess.run(
                    [*command, "--key", key],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except Exception:
                continue

            value = result.stdout.strip()
            if value:
                return self._split_keywords(value)

        return []

    def _match_prefix(self, query: str) -> Optional[str]:
        q = query.strip()
        if not q:
            return ""

        lowered = q.lower()
        matched_keyword = None
        for keyword in self.keywords:
            if lowered.startswith(keyword.lower()):
                matched_keyword = keyword
                break
        if matched_keyword is None:
            return q

        remainder = q[len(matched_keyword) :].strip()
        if remainder.startswith(":"):
            remainder = remainder[1:].strip()
        return remainder

    @staticmethod
    def _parse_interface(text: str) -> Optional[ipaddress.IPv4Interface]:
        cleaned = text.strip().strip(",")
        if not cleaned:
            return None

        try:
            if "/" in cleaned:
                return ipaddress.ip_interface(cleaned)

            parts = cleaned.split()
            if len(parts) == 2:
                return ipaddress.ip_interface(f"{parts[0]}/{parts[1]}")
        except ValueError:
            return None

        return None

    @staticmethod
    def _host_range(network: ipaddress.IPv4Network, ip: ipaddress.IPv4Address) -> Tuple[str, str, int]:
        if network.prefixlen <= 30:
            first = ipaddress.IPv4Address(int(network.network_address) + 1)
            last = ipaddress.IPv4Address(int(network.broadcast_address) - 1)
            usable = max(int(network.num_addresses) - 2, 0)
        elif network.prefixlen == 31:
            first = network.network_address
            last = network.broadcast_address
            usable = 2
        else:
            first = ip
            last = ip
            usable = 1

        return str(first), str(last), usable

    @staticmethod
    def _copy_to_clipboard(value: str) -> bool:
        if not value:
            return False

        try:
            bus = dbus.SessionBus()
            proxy = bus.get_object("org.kde.klipper", "/klipper")
            iface = dbus.Interface(proxy, "org.kde.klipper.klipper")
            iface.setClipboardContents(value)
            return True
        except Exception:
            pass

        commands = [
            ("wl-copy", []),
            ("xclip", ["-selection", "clipboard"]),
            ("xsel", ["--clipboard", "--input"]),
        ]

        for command, args in commands:
            if shutil.which(command):
                try:
                    subprocess.run([command, *args], input=value.encode("utf-8"), check=False)
                    return True
                except Exception:
                    continue

        return False

    @staticmethod
    def _load_cached_values() -> Dict[str, str]:
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except Exception:
            pass
        return {}

    @staticmethod
    def _save_cached_values(values: Dict[str, str]) -> None:
        try:
            os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
            tmp_path = f"{CACHE_PATH}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as handle:
                json.dump(values, handle, ensure_ascii=False)
            os.replace(tmp_path, CACHE_PATH)
        except Exception:
            pass

    def _make_match(
        self,
        match_id: str,
        text: str,
        subtext: str,
        relevance: float,
        match_type: int,
        with_actions: bool = True,
    ) -> Tuple[str, str, str, int, float, dbus.Dictionary]:
        props: Dict[str, object] = {
            "subtext": subtext,
            "category": "Subnetting",
        }

        if with_actions:
            props["actions"] = dbus.Array(["copy"], signature="s")

        return (
            match_id,
            text,
            "network-wired",
            match_type,
            relevance,
            dbus.Dictionary(props, signature="sv"),
        )

    def _build_matches(self, interface: ipaddress.IPv4Interface) -> List[Tuple[str, str, str, int, float, dbus.Dictionary]]:
        network = interface.network
        ip = interface.ip
        netmask = network.netmask
        broadcast = network.broadcast_address
        wildcard = network.hostmask
        total = network.num_addresses
        first, last, usable = self._host_range(network, ip)

        cidr = f"{ip}/{network.prefixlen}"
        summary = (
            f"Network {network.network_address}/{network.prefixlen} | "
            f"Hosts {usable} ({first}–{last})"
        )

        matches: List[Tuple[str, str, str, int, float, dbus.Dictionary]] = [
            self._make_match(
                "summary",
                summary,
                f"Netmask {netmask} • Broadcast {broadcast} • Total {total}",
                relevance=1.0,
                match_type=100,
            )
        ]

        details = [
            ("ip", f"IP: {ip}", f"Input {cidr}"),
            ("network", f"Network: {network.network_address}", cidr),
            ("netmask", f"Netmask: {netmask}", f"/{network.prefixlen}"),
            ("wildcard", f"Wildcard: {wildcard}", f"Inverse of {netmask}"),
            ("broadcast", f"Broadcast: {broadcast}", f"{network.network_address}/{network.prefixlen}"),
            ("first", f"First host: {first}", f"Usable hosts: {usable}"),
            ("last", f"Last host: {last}", f"Usable hosts: {usable}"),
            ("usable", f"Usable hosts: {usable}", f"Total addresses: {total}"),
            ("total", f"Total addresses: {total}", f"Prefix /{network.prefixlen}"),
        ]

        for idx, (key, text, subtext) in enumerate(details, start=1):
            match_id = f"{key}:{text.split(':', 1)[1].strip()}"
            matches.append(
                self._make_match(
                    match_id,
                    text,
                    subtext,
                    relevance=0.95 - (idx * 0.02),
                    match_type=30,
                )
            )

        return matches

    @dbus.service.method(DBUS_INTERFACE, out_signature="a(sss)")
    def Actions(self) -> List[Tuple[str, str, str]]:  # noqa: N802 - DBus API name
        return [("copy", "Copy", "edit-copy")]

    @dbus.service.method(DBUS_INTERFACE, in_signature="", out_signature="a{sv}")
    def Config(self) -> dbus.Dictionary:  # noqa: N802 - DBus API name
        self.keywords = self._load_keywords()
        self.primary_keyword = self.keywords[0] if self.keywords else DEFAULT_KEYWORD
        config = {
            "MinLetterCount": dbus.Int32(1),
            "TriggerWords": dbus.Array(self.keywords, signature="s"),
        }
        return dbus.Dictionary(config, signature="sv")

    @dbus.service.method(DBUS_INTERFACE, in_signature="s")
    def SetActivationToken(self, token: str) -> None:  # noqa: N802 - DBus API name
        self._activation_token = token

    @dbus.service.method(DBUS_INTERFACE, in_signature="ss")
    def Run(self, matchId: str, actionId: str) -> None:  # noqa: N802 - DBus API name
        value = self._last_values.get(matchId, "")
        if not value:
            cached = self._load_cached_values()
            value = cached.get(matchId, "")
        if not value:
            return
        self._copy_to_clipboard(value)

    @dbus.service.method(DBUS_INTERFACE)
    def Teardown(self) -> None:  # noqa: N802 - DBus API name
        self._last_values.clear()

    @dbus.service.method(DBUS_INTERFACE, in_signature="s", out_signature="a(sssida{sv})")
    def Match(self, query: str):  # noqa: N802 - DBus API name
        remainder = self._match_prefix(query)
        if remainder is None:
            return []

        self._last_values.clear()

        if not remainder:
            help_match = self._make_match(
                "help",
                f"{self.primary_keyword} 192.168.1.10/24",
                "Provide an IPv4 address with CIDR or netmask",
                relevance=0.3,
                match_type=10,
                with_actions=False,
            )
            return [help_match]

        interface = self._parse_interface(remainder)
        if not interface or not isinstance(interface, ipaddress.IPv4Interface):
            error_match = self._make_match(
                "error",
                "Invalid IPv4 address or netmask",
                "Try: 192.168.1.10/24 or 192.168.1.10 255.255.255.0",
                relevance=0.4,
                match_type=10,
                with_actions=False,
            )
            return [error_match]

        matches = self._build_matches(interface)
        for match_id, text, _icon, _type, _rel, _props in matches:
            if match_id == "summary":
                self._last_values[match_id] = text
            else:
                self._last_values[match_id] = text.split(":", 1)[1].strip()

        self._save_cached_values(self._last_values)
        return matches


def main() -> int:
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    dbus.service.BusName(SERVICE_NAME, bus)
    SubnettingRunner(bus, OBJECT_PATH)

    loop = GLib.MainLoop()
    loop.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
