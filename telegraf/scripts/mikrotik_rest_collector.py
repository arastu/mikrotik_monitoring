#!/usr/bin/env python3

import json
import math
import os
import sys
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from requests.auth import HTTPBasicAuth


def getenv_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def escape_tag(value: Any) -> str:
    text = str(value)
    return text.replace("\\", "\\\\").replace(" ", "\\ ").replace(",", "\\,").replace("=", "\\=")


def escape_field_string(value: Any) -> str:
    text = str(value)
    return text.replace("\\", "\\\\").replace('"', '\\"')


def format_line(measurement: str, tags: Dict[str, Any], fields: Dict[str, Any], ts_ns: int) -> Optional[str]:
    cleaned_fields: List[str] = []
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, bool):
            cleaned_fields.append(f"{key}={'true' if value else 'false'}")
        elif isinstance(value, int):
            cleaned_fields.append(f"{key}={value}i")
        elif isinstance(value, float):
            cleaned_fields.append(f"{key}={value}")
        else:
            cleaned_fields.append(f'{key}="{escape_field_string(value)}"')

    if not cleaned_fields:
        return None

    tag_pairs = [f"{key}={escape_tag(value)}" for key, value in sorted(tags.items()) if value not in (None, "")]
    tag_segment = "," + ",".join(tag_pairs) if tag_pairs else ""
    return f"{measurement}{tag_segment} {','.join(cleaned_fields)} {ts_ns}"


def parse_ros_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "yes", "on", "enabled", "bound", "running"}:
        return True
    if text in {"false", "no", "off", "disabled", "waiting", "stopped"}:
        return False
    return None


def parse_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    text = str(value).strip()
    try:
        return int(float(text))
    except ValueError:
        return None


def parse_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def parse_uptime(value: str) -> Optional[int]:
    if not value:
        return None
    total = 0
    number = ""
    suffix_seconds = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}

    idx = 0
    while idx < len(value):
        ch = value[idx]
        if ch.isdigit():
            number += ch
            idx += 1
            continue
        if ch in suffix_seconds and number:
            total += int(number) * suffix_seconds[ch]
            number = ""
            idx += 1
            continue
        if ch == ":":
            parts = value[idx - len(number):].split(":")
            if len(parts) == 3:
                try:
                    hours, minutes, seconds = [int(part) for part in parts]
                    total += hours * 3600 + minutes * 60 + seconds
                    return total
                except ValueError:
                    return None
        idx += 1

    return total if total > 0 else None


def parse_rate_mbps(value: Any) -> Optional[float]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    first = text.split()[0]
    return parse_float(first)


_SIZE_UNITS = {
    "b": 1, "": 1,
    "kib": 1024, "kb": 1000, "k": 1024,
    "mib": 1024 ** 2, "mb": 1000 ** 2, "m": 1024 ** 2,
    "gib": 1024 ** 3, "gb": 1000 ** 3, "g": 1024 ** 3,
    "tib": 1024 ** 4, "tb": 1000 ** 4, "t": 1024 ** 4,
}


def parse_size_bytes(value: Any) -> Optional[int]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    # Already a raw integer string
    try:
        return int(text)
    except ValueError:
        pass
    num = ""
    idx = 0
    while idx < len(text) and (text[idx].isdigit() or text[idx] in ".-"):
        num += text[idx]
        idx += 1
    unit = text[idx:].strip().lower()
    n = parse_float(num)
    if n is None:
        return None
    mult = _SIZE_UNITS.get(unit)
    if mult is None:
        return None
    return int(n * mult)


def parse_rfc3339_to_epoch(value: Any) -> Optional[int]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    # RouterOS returns things like "2026-03-23 14:35:15" or "mar/23/2026 14:35:15"
    import datetime as _dt
    fmts = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%b/%d/%Y %H:%M:%S")
    for f in fmts:
        try:
            return int(_dt.datetime.strptime(text, f).replace(tzinfo=_dt.timezone.utc).timestamp())
        except ValueError:
            continue
    return None


class RouterOSRest:
    def __init__(self) -> None:
        host = os.environ["MIKROTIK_HOST"]
        scheme = os.getenv("MIKROTIK_REST_SCHEME", "https")
        port = os.getenv("MIKROTIK_REST_PORT", "443")
        self.base_url = f"{scheme}://{host}:{port}/rest"
        self.timeout = int(os.getenv("MIKROTIK_REST_TIMEOUT", "10"))
        self.session = requests.Session()
        self.session.auth = HTTPBasicAuth(os.environ["MIKROTIK_REST_USER"], os.environ["MIKROTIK_REST_PASSWORD"])
        self.session.verify = getenv_bool("MIKROTIK_REST_VERIFY_TLS", False)
        self.session.headers.update({"Content-Type": "application/json"})

    def print_path(
        self,
        path: str,
        proplist: Optional[Iterable[str]] = None,
        query: Optional[List[str]] = None,
    ) -> Tuple[bool, Any]:
        payload: Dict[str, Any] = {}
        if proplist:
            payload[".proplist"] = ",".join(proplist)
        if query:
            payload[".query"] = query
        try:
            response = self.session.post(f"{self.base_url}{path}/print", data=json.dumps(payload), timeout=self.timeout)
            response.raise_for_status()
            return True, response.json()
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)

    def probe_resource(self) -> Optional[float]:
        started = time.perf_counter()
        try:
            response = self.session.post(
                f"{self.base_url}/system/resource/print",
                data="{}",
                timeout=self.timeout,
            )
            response.raise_for_status()
            _ = response.json()
            return (time.perf_counter() - started) * 1000
        except Exception:  # noqa: BLE001
            return None


def count_by(items: List[Dict[str, Any]], key: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for item in items:
        value = str(item.get(key, "unknown") or "unknown")
        counts[value] = counts.get(value, 0) + 1
    return counts


def main() -> int:
    router = os.getenv("MIKROTIK_DISPLAY_NAME", os.getenv("MIKROTIK_HOST", "mikrotik"))
    now_ns = time.time_ns()
    lines: List[str] = []
    api = RouterOSRest()

    def emit(measurement: str, tags: Dict[str, Any], fields: Dict[str, Any]) -> None:
        line = format_line(measurement, {"router": router, **tags}, fields, now_ns)
        if line:
            lines.append(line)

    endpoints = [
        ("system_identity", "/system/identity", ["name"]),
        ("system_resource", "/system/resource", ["cpu-load", "free-memory", "total-memory", "free-hdd-space", "total-hdd-space", "bad-blocks", "uptime", "version", "board-name", "platform", "architecture-name"]),
        ("system_routerboard", "/system/routerboard", ["model", "serial-number", "current-firmware", "factory-firmware", "board-name"]),
        ("system_clock", "/system/clock", ["date", "time", "time-zone-name", "gmt-offset"]),
        ("system_license", "/system/license", ["software-id", "nlevel", "level", "system-id"]),
        ("system_note", "/system/note", ["note", "show-at-login"]),
        ("system_health", "/system/health", None),
        ("interface_inventory", "/interface", ["name", "type", "disabled", "running", "actual-mtu", "l2mtu", "mac-address", "last-link-up-time", "link-downs"]),
        ("ip_addresses", "/ip/address", ["interface", "address", "network", "dynamic", "disabled"]),
        ("dhcp_leases", "/ip/dhcp-server/lease", ["address", "mac-address", "server", "status", "dynamic", "expires-after", "last-seen", "active-address"]),
        ("routes", "/ip/route", ["dst-address", "gateway", "routing-table", "dynamic", "disabled", "active", "static", "connect", "blackhole", "distance"]),
        ("neighbors", "/ip/neighbor", ["address", "interface", "platform", "identity"]),
        ("arp", "/ip/arp", ["address", "interface", "dynamic", "complete", "status"]),
        ("bridge_hosts", "/interface/bridge/host", ["mac-address", "on-interface", "bridge", "local", "age"]),
        ("wifi_registrations", "/interface/wifi/registration-table", ["interface", "mac-address", "uptime", "signal", "tx-rate", "rx-rate", "ssid"]),
        ("wireless_registrations", "/interface/wireless/registration-table", ["interface", "mac-address", "uptime", "signal-strength", "tx-rate", "rx-rate"]),
        ("conntrack", "/ip/firewall/connection/tracking", ["max-entries", "total-entries", "total-ip4-entries", "total-ip6-entries", "enabled", "active-ipv4", "active-ipv6"]),
        ("firewall_filter", "/ip/firewall/filter", ["chain", "action", "bytes", "packets", "comment", "disabled", "dynamic", "invalid"]),
        ("firewall_nat", "/ip/firewall/nat", ["chain", "action", "bytes", "packets", "comment", "disabled", "dynamic", "invalid"]),
        ("firewall_mangle", "/ip/firewall/mangle", ["chain", "action", "bytes", "packets", "comment", "disabled", "dynamic", "invalid"]),
        ("firewall_raw", "/ip/firewall/raw", ["chain", "action", "bytes", "packets", "comment", "disabled", "dynamic", "invalid"]),
        ("queue_simple", "/queue/simple", ["name", "target", "bytes", "packets", "dropped", "rate", "max-limit", "disabled", "invalid"]),
        ("queue_tree", "/queue/tree", ["name", "parent", "bytes", "packets", "dropped", "rate", "max-limit", "disabled", "invalid"]),
        ("wireguard_peers", "/interface/wireguard/peers", ["name", "interface", "public-key", "comment", "rx", "tx", "last-handshake", "disabled", "current-endpoint-address", "current-endpoint-port"]),
        ("ovpn_clients", "/interface/ovpn-server", ["name", "user", "client-address", "uptime"]),
        ("ppp_active", "/ppp/active", ["name", "service", "caller-id", "address", "uptime"]),
        ("dns_settings", "/ip/dns", ["cache-size", "cache-used", "cache-max-ttl", "max-concurrent-queries", "max-concurrent-tcp-sessions"]),
        ("ip_pools", "/ip/pool", ["name", "ranges"]),
        ("ip_pool_used", "/ip/pool/used", ["pool", "address"]),
        ("scheduler", "/system/scheduler", ["name", "next-run", "run-count", "disabled", "interval", "start-date", "start-time"]),
        ("certificates", "/certificate", ["name", "invalid-after", "invalid-before", "common-name", "issuer"]),
        ("ipsec_peers", "/ip/ipsec/active-peers", ["local-address", "remote-address", "state", "uptime"]),
    ]

    endpoint_status: Dict[str, int] = {}
    results: Dict[str, Any] = {}
    for key, path, proplist in endpoints:
        ok, payload = api.print_path(path, proplist=proplist)
        endpoint_status[key] = 1 if ok else 0
        results[key] = payload if ok else []
        emit("mikrotik_rest_endpoint", {"endpoint": key}, {"up": endpoint_status[key]})

    probe_samples: List[float] = []
    probe_attempts = 3
    for _ in range(probe_attempts):
        sample = api.probe_resource()
        if sample is not None:
            probe_samples.append(sample)
    packet_loss = ((probe_attempts - len(probe_samples)) / probe_attempts) * 100
    emit(
        "mikrotik_probe",
        {"target": os.getenv("MIKROTIK_HOST", router), "url": os.getenv("MIKROTIK_HOST", router)},
        {
            "average_response_ms": sum(probe_samples) / len(probe_samples) if probe_samples else None,
            "maximum_response_ms": max(probe_samples) if probe_samples else None,
            "minimum_response_ms": min(probe_samples) if probe_samples else None,
            "percent_packet_loss": packet_loss,
            "packets_transmitted": probe_attempts,
            "packets_received": len(probe_samples),
            "result_code": 0 if probe_samples else 1,
        },
    )

    resource = results["system_resource"][0] if results["system_resource"] else {}
    identity = results["system_identity"][0] if results["system_identity"] else {}
    routerboard = results["system_routerboard"][0] if results["system_routerboard"] else {}
    clock = results["system_clock"][0] if results["system_clock"] else {}
    license_info = results["system_license"][0] if results["system_license"] else {}
    note = results["system_note"][0] if results["system_note"] else {}
    emit(
        "mikrotik_system",
        {},
        {
            "up": 1 if results["system_resource"] else 0,
            "cpu_load_percent": parse_int(resource.get("cpu-load")),
            "free_memory_bytes": parse_int(resource.get("free-memory")),
            "total_memory_bytes": parse_int(resource.get("total-memory")),
            "free_disk_bytes": parse_int(resource.get("free-hdd-space")),
            "total_disk_bytes": parse_int(resource.get("total-hdd-space")),
            "bad_blocks_percent": parse_int(resource.get("bad-blocks")),
            "cpu_frequency_mhz": parse_int(resource.get("cpu-frequency")),
            "uptime_seconds": parse_uptime(str(resource.get("uptime", ""))),
            "version": resource.get("version"),
            "board_name": resource.get("board-name"),
            "platform": resource.get("platform"),
            "architecture": resource.get("architecture-name"),
        },
    )
    emit(
        "mikrotik_identity",
        {"identity": identity.get("name", router)},
        {"value": 1},
    )
    emit(
        "mikrotik_routerboard",
        {
            "board_name": routerboard.get("board-name", resource.get("board-name", "")),
            "model": routerboard.get("model", ""),
            "serial_number": routerboard.get("serial-number", ""),
            "current_firmware": routerboard.get("current-firmware", ""),
            "factory_firmware": routerboard.get("factory-firmware", ""),
        },
        {"value": 1},
    )
    emit(
        "mikrotik_license",
        {
            "software_id": license_info.get("software-id", ""),
            "license_level": license_info.get("level", license_info.get("nlevel", "")),
            "system_id": license_info.get("system-id", ""),
        },
        {"value": 1},
    )
    emit(
        "mikrotik_clock",
        {
            "date": clock.get("date", ""),
            "time_zone": clock.get("time-zone-name", ""),
            "gmt_offset": clock.get("gmt-offset", ""),
        },
        {"value": 1},
    )
    emit(
        "mikrotik_note",
        {
            "note": note.get("note", ""),
            "show_at_login": note.get("show-at-login", ""),
        },
        {"value": 1},
    )

    for sensor in results["system_health"]:
        name = sensor.get("name") or sensor.get(".id") or "sensor"
        value = parse_float(sensor.get("value"))
        unit = sensor.get("type") or sensor.get("unit") or ""
        emit("mikrotik_health_sensor", {"sensor": name, "unit": unit}, {"value": value})

    for item in results["interface_inventory"]:
        name = item.get("name")
        if not name:
            continue
        emit(
            "mikrotik_interface_inventory",
            {"interface": name, "type": item.get("type", "unknown")},
            {
                "disabled": 1 if parse_ros_bool(item.get("disabled")) else 0,
                "running": 1 if parse_ros_bool(item.get("running")) else 0,
                "actual_mtu": parse_int(item.get("actual-mtu")),
                "l2mtu": parse_int(item.get("l2mtu")),
                "link_downs": parse_int(item.get("link-downs")),
                "last_link_up_seconds": parse_uptime(str(item.get("last-link-up-time", ""))),
                "mac_address": item.get("mac-address"),
            },
        )

    family_counts = {"ipv4": 0, "ipv6": 0}
    interface_ip_counts: Dict[str, int] = {}
    for item in results["ip_addresses"]:
        interface = item.get("interface", "unknown")
        address = str(item.get("address", ""))
        interface_ip_counts[interface] = interface_ip_counts.get(interface, 0) + 1
        if ":" in address:
            family_counts["ipv6"] += 1
        else:
            family_counts["ipv4"] += 1
    emit("mikrotik_ip_address_summary", {}, family_counts)
    for interface, count in interface_ip_counts.items():
        emit("mikrotik_ip_address_interface", {"interface": interface}, {"count": count})

    lease_counts = count_by(results["dhcp_leases"], "status")
    emit("mikrotik_dhcp_summary", {}, {"total": len(results["dhcp_leases"])})
    for status, count in lease_counts.items():
        emit("mikrotik_dhcp_status", {"status": status}, {"count": count})
    for item in results["dhcp_leases"]:
        address = item.get("address") or item.get("active-address")
        if not address:
            continue
        emit(
            "mikrotik_dhcp_lease",
            {
                "address": address,
                "server": item.get("server", "unknown"),
                "status": item.get("status", "unknown"),
                "mac": item.get("mac-address", "unknown"),
            },
            {
                "dynamic": 1 if parse_ros_bool(item.get("dynamic")) else 0,
                "expires_seconds": parse_uptime(str(item.get("expires-after", ""))),
                "last_seen_seconds": parse_uptime(str(item.get("last-seen", ""))),
            },
        )

    route_total = len(results["routes"])
    route_active = 0
    route_dynamic = 0
    route_static = 0
    route_connected = 0
    route_blackhole = 0
    tables: Dict[str, int] = {}
    for item in results["routes"]:
        route_active += 1 if parse_ros_bool(item.get("active")) else 0
        route_dynamic += 1 if parse_ros_bool(item.get("dynamic")) else 0
        route_static += 1 if parse_ros_bool(item.get("static")) else 0
        route_connected += 1 if parse_ros_bool(item.get("connect")) else 0
        route_blackhole += 1 if parse_ros_bool(item.get("blackhole")) else 0
        table = item.get("routing-table", "main")
        tables[table] = tables.get(table, 0) + 1
    emit(
        "mikrotik_route_summary",
        {},
        {
            "total": route_total,
            "active": route_active,
            "dynamic": route_dynamic,
            "static": route_static,
            "connected": route_connected,
            "blackhole": route_blackhole,
        },
    )
    for table, count in tables.items():
        emit("mikrotik_route_table", {"routing_table": table}, {"count": count})

    neighbors = results["neighbors"]
    emit("mikrotik_neighbor_summary", {}, {"total": len(neighbors)})
    for item in neighbors:
        emit(
            "mikrotik_neighbor",
            {
                "identity": item.get("identity", "unknown"),
                "platform": item.get("platform", "unknown"),
                "interface": item.get("interface", "unknown"),
            },
            {"seen": 1},
        )

    arp_total = len(results["arp"])
    arp_dynamic = 0
    arp_complete = 0
    for item in results["arp"]:
        arp_dynamic += 1 if parse_ros_bool(item.get("dynamic")) else 0
        arp_complete += 1 if parse_ros_bool(item.get("complete")) else 0
    emit("mikrotik_arp_summary", {}, {"total": arp_total, "dynamic": arp_dynamic, "complete": arp_complete})

    bridge_total = len(results["bridge_hosts"])
    bridge_local = 0
    bridge_by_iface: Dict[str, int] = {}
    for item in results["bridge_hosts"]:
        bridge_local += 1 if parse_ros_bool(item.get("local")) else 0
        iface = item.get("on-interface", "unknown")
        bridge_by_iface[iface] = bridge_by_iface.get(iface, 0) + 1
    emit("mikrotik_bridge_host_summary", {}, {"total": bridge_total, "local": bridge_local})
    for iface, count in bridge_by_iface.items():
        emit("mikrotik_bridge_host_interface", {"interface": iface}, {"count": count})

    wifi_sources = [
        ("wifi", results["wifi_registrations"], "signal"),
        ("wireless", results["wireless_registrations"], "signal-strength"),
    ]
    total_clients = 0
    per_interface_clients: Dict[str, int] = {}
    for family, items, signal_key in wifi_sources:
        for item in items:
            total_clients += 1
            interface = item.get("interface", "unknown")
            per_interface_clients[interface] = per_interface_clients.get(interface, 0) + 1
            signal = parse_float(item.get(signal_key))
            tx_rate = parse_rate_mbps(item.get("tx-rate"))
            rx_rate = parse_rate_mbps(item.get("rx-rate"))
            emit(
                "mikrotik_wifi_client",
                {
                    "family": family,
                    "interface": interface,
                    "client_mac": item.get("mac-address", "unknown"),
                    "ssid": item.get("ssid", ""),
                },
                {
                    "signal_dbm": signal,
                    "tx_rate_mbps": tx_rate,
                    "rx_rate_mbps": rx_rate,
                    "uptime_seconds": parse_uptime(str(item.get("uptime", ""))),
                    "connected": 1,
                },
            )
    emit("mikrotik_wifi_summary", {}, {"clients": total_clients})
    for interface, count in per_interface_clients.items():
        emit("mikrotik_wifi_interface", {"interface": interface}, {"clients": count})

    conntrack_items = results.get("conntrack") or []
    conntrack = conntrack_items[0] if conntrack_items else {}
    if conntrack:
        max_entries = parse_int(conntrack.get("max-entries"))
        total_entries = parse_int(conntrack.get("total-entries"))
        used_pct = None
        if max_entries and total_entries is not None and max_entries > 0:
            used_pct = (total_entries / max_entries) * 100
        emit(
            "mikrotik_conntrack",
            {},
            {
                "max_entries": max_entries,
                "total_entries": total_entries,
                "total_ipv4": parse_int(conntrack.get("total-ip4-entries")),
                "total_ipv6": parse_int(conntrack.get("total-ip6-entries")),
                "used_percent": used_pct,
                "enabled": 1 if parse_ros_bool(conntrack.get("enabled")) or str(conntrack.get("enabled", "")).lower() == "auto" else 0,
                "active_ipv4": 1 if parse_ros_bool(conntrack.get("active-ipv4")) else 0,
                "active_ipv6": 1 if parse_ros_bool(conntrack.get("active-ipv6")) else 0,
            },
        )

    for fwtype in ("filter", "nat", "mangle", "raw"):
        items = results.get(f"firewall_{fwtype}") or []
        chain_totals: Dict[str, Dict[str, int]] = {}
        for item in items:
            chain = item.get("chain", "unknown")
            action = item.get("action", "unknown")
            comment = item.get("comment", "") or ""
            rule_bytes = parse_int(item.get("bytes")) or 0
            rule_packets = parse_int(item.get("packets")) or 0
            emit(
                "mikrotik_firewall_rule",
                {"table": fwtype, "chain": chain, "action": action, "comment": comment[:64]},
                {
                    "bytes": rule_bytes,
                    "packets": rule_packets,
                    "disabled": 1 if parse_ros_bool(item.get("disabled")) else 0,
                    "dynamic": 1 if parse_ros_bool(item.get("dynamic")) else 0,
                    "invalid": 1 if parse_ros_bool(item.get("invalid")) else 0,
                },
            )
            agg = chain_totals.setdefault(chain, {"bytes": 0, "packets": 0, "rules": 0})
            agg["bytes"] += rule_bytes
            agg["packets"] += rule_packets
            agg["rules"] += 1
        for chain, agg in chain_totals.items():
            emit("mikrotik_firewall_chain", {"table": fwtype, "chain": chain}, agg)

    for qtype in ("simple", "tree"):
        items = results.get(f"queue_{qtype}") or []
        for item in items:
            name = item.get("name") or item.get(".id") or "queue"
            parent = item.get("parent", "") or item.get("target", "")
            b = item.get("bytes", "0/0")
            p = item.get("packets", "0/0")
            dropped = item.get("dropped", "0/0")
            rate = item.get("rate", "0/0")
            def split_pair(v: Any) -> Tuple[Optional[int], Optional[int]]:
                txt = str(v or "")
                if "/" in txt:
                    a, b2 = txt.split("/", 1)
                    return parse_int(a.strip()), parse_int(b2.strip())
                return parse_int(txt), None
            up_bytes, down_bytes = split_pair(b)
            up_pkts, down_pkts = split_pair(p)
            up_drop, down_drop = split_pair(dropped)
            up_rate, down_rate = split_pair(rate)
            emit(
                "mikrotik_queue",
                {"qtype": qtype, "name": name, "parent": parent},
                {
                    "upload_bytes": up_bytes, "download_bytes": down_bytes,
                    "upload_packets": up_pkts, "download_packets": down_pkts,
                    "upload_dropped": up_drop, "download_dropped": down_drop,
                    "upload_rate_bps": up_rate, "download_rate_bps": down_rate,
                    "disabled": 1 if parse_ros_bool(item.get("disabled")) else 0,
                    "invalid": 1 if parse_ros_bool(item.get("invalid")) else 0,
                },
            )

    wg_peers = results.get("wireguard_peers") or []
    emit("mikrotik_wireguard_summary", {}, {"peers_total": len(wg_peers)})
    for item in wg_peers:
        handshake = parse_uptime(str(item.get("last-handshake", "")))
        emit(
            "mikrotik_wireguard_peer",
            {
                "interface": item.get("interface", "unknown"),
                "name": item.get("name", "") or item.get("comment", "") or item.get("public-key", "")[:16],
                "public_key": item.get("public-key", "")[:16],
            },
            {
                "rx_bytes": parse_size_bytes(item.get("rx")),
                "tx_bytes": parse_size_bytes(item.get("tx")),
                "last_handshake_seconds_ago": handshake,
                "disabled": 1 if parse_ros_bool(item.get("disabled")) else 0,
                "endpoint_port": parse_int(item.get("current-endpoint-port")),
                "connected": 1 if handshake is not None and handshake < 180 else 0,
            },
        )

    ovpn = results.get("ovpn_clients") or []
    emit("mikrotik_ovpn_summary", {}, {"sessions": len(ovpn)})
    for item in ovpn:
        emit(
            "mikrotik_ovpn_session",
            {"name": item.get("name", ""), "user": item.get("user", "")},
            {
                "client_address": item.get("client-address", ""),
                "uptime_seconds": parse_uptime(str(item.get("uptime", ""))),
                "connected": 1,
            },
        )

    ppp_active = results.get("ppp_active") or []
    emit("mikrotik_ppp_summary", {}, {"sessions": len(ppp_active)})
    for item in ppp_active:
        emit(
            "mikrotik_ppp_session",
            {"name": item.get("name", ""), "service": item.get("service", "")},
            {
                "uptime_seconds": parse_uptime(str(item.get("uptime", ""))),
                "connected": 1,
            },
        )

    ipsec = results.get("ipsec_peers") or []
    emit("mikrotik_ipsec_summary", {}, {"active_peers": len(ipsec)})
    for item in ipsec:
        emit(
            "mikrotik_ipsec_peer",
            {"remote": item.get("remote-address", ""), "local": item.get("local-address", "")},
            {
                "state": item.get("state", ""),
                "uptime_seconds": parse_uptime(str(item.get("uptime", ""))),
                "established": 1 if str(item.get("state", "")).lower() in {"established", "mature"} else 0,
            },
        )

    dns_items = results.get("dns_settings") or []
    dns = dns_items[0] if dns_items else {}
    if dns:
        cache_size = parse_size_bytes(dns.get("cache-size"))
        cache_used = parse_size_bytes(dns.get("cache-used"))
        pct = None
        if cache_size and cache_used is not None and cache_size > 0:
            pct = (cache_used / cache_size) * 100
        emit(
            "mikrotik_dns",
            {},
            {
                "cache_size_bytes": cache_size,
                "cache_used_bytes": cache_used,
                "cache_used_percent": pct,
                "max_concurrent_queries": parse_int(dns.get("max-concurrent-queries")),
                "max_concurrent_tcp_sessions": parse_int(dns.get("max-concurrent-tcp-sessions")),
            },
        )

    pools = {p.get("name"): p for p in (results.get("ip_pools") or []) if p.get("name")}
    pool_used_counts: Dict[str, int] = {}
    for item in results.get("ip_pool_used") or []:
        pool_name = item.get("pool", "unknown")
        pool_used_counts[pool_name] = pool_used_counts.get(pool_name, 0) + 1
    for name, pool in pools.items():
        ranges = str(pool.get("ranges", ""))
        total = 0
        for r in ranges.split(","):
            r = r.strip()
            if "-" in r:
                lo, hi = r.split("-", 1)
                try:
                    a = int(lo.split(".")[-1]); b2 = int(hi.split(".")[-1])
                    total += max(0, b2 - a + 1)
                except ValueError:
                    pass
            elif r:
                total += 1
        used = pool_used_counts.get(name, 0)
        used_pct = (used / total * 100) if total else None
        emit(
            "mikrotik_ip_pool",
            {"pool": name},
            {"total": total, "used": used, "available": max(0, total - used), "used_percent": used_pct},
        )

    for item in results.get("scheduler") or []:
        name = item.get("name", "unknown")
        emit(
            "mikrotik_scheduler",
            {"name": name},
            {
                "run_count": parse_int(item.get("run-count")),
                "disabled": 1 if parse_ros_bool(item.get("disabled")) else 0,
            },
        )

    now_epoch = int(time.time())
    for item in results.get("certificates") or []:
        name = item.get("name", "unknown")
        invalid_after = parse_rfc3339_to_epoch(item.get("invalid-after"))
        days_left = None
        if invalid_after is not None:
            days_left = (invalid_after - now_epoch) / 86400
        emit(
            "mikrotik_certificate",
            {"name": name, "common_name": item.get("common-name", "")},
            {
                "invalid_after_epoch": invalid_after,
                "days_until_expiry": days_left,
                "expired": 1 if days_left is not None and days_left < 0 else 0,
            },
        )

    if not lines:
        sys.stderr.write("collector produced no metrics\n")
        return 1

    sys.stdout.write("\n".join(lines))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
