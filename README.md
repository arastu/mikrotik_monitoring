<h1 align="center">MikroTik Monitoring Stack</h1>

<p align="center">
  A turnkey, Docker-based monitoring stack for <b>MikroTik RouterOS v7</b>.<br/>
  Metrics, logs, dashboards, and alerts — all provisioned out of the box.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/RouterOS-v7-blue?logo=mikrotik" />
  <img src="https://img.shields.io/badge/Prometheus-ready-orange?logo=prometheus" />
  <img src="https://img.shields.io/badge/Grafana-dashboard-F46800?logo=grafana&logoColor=white" />
  <img src="https://img.shields.io/badge/Loki-logs-lightgrey?logo=grafana" />
  <img src="https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white" />
</p>

<p align="center">
  <img src="dashboard.jpeg" alt="Dashboard preview" width="92%"/>
</p>

---

> [!IMPORTANT]
> **Run this on a host inside your MikroTik LAN** — a spare laptop, Raspberry Pi, mini-PC, NAS, or home server works perfectly. The stack talks to the router over **SNMP (UDP/161)** and **REST (TCP/80 or 443)** on a **private LAN address** (`192.168.x.x`, `10.x.x.x`, etc.), so hosting it on a cloud VPS or anything outside the router's network will not work without punching holes through your firewall (not recommended).
>
> A **Raspberry Pi 4 / 5** is an ideal always-on target: low power, quiet, and more than enough CPU for this stack.

## ✨ Features

- 📊 **Grafana** dashboard with 12 sections covering system, network, wireless, firewall, queues, VPN, DHCP/DNS, routing, certificates, and logs
- 🔌 **Dual collection** — SNMP for interface counters, RouterOS REST for everything else
- 🚨 **15 built-in Prometheus alerts** — CPU/RAM/disk, temperature, packet loss, conntrack saturation, interface flapping, DHCP pool exhaustion, cert expiry, WireGuard/IPsec peer health
- 📝 **Log pipeline** via Loki (REST polling) with optional `promtail` syslog ingress
- 🐳 **One-command deploy** with Docker Compose

## 📑 Table of Contents

- [Architecture](#-architecture)
- [What's Collected](#-whats-collected)
- [Quick Start](#-quick-start)
- [RouterOS Configuration](#-routeros-configuration)
- [Compatibility](#-compatibility)
- [Validation](#-validation)
- [Repo Layout](#-repo-layout)
- [Extending](#-extending)
- [References](#-references)

## 🏗 Architecture

```
          ┌──────────────┐
          │  MikroTik    │
          │  RouterOS 7  │
          └──┬────┬────┬─┘
       SNMP  │    │ REST│  Syslog (opt.)
             ▼    ▼    ▼
        ┌──────────────────┐       ┌────────────┐
        │     Telegraf     │──────▶│ Prometheus │──▶ Alertmanager
        │  (SNMP + exec)   │       └─────┬──────┘
        └─────────┬────────┘             │
                  │                      ▼
           Log pusher                 ┌────────┐
                  │                   │Grafana │
                  ▼                   └────────┘
               ┌──────┐                   ▲
               │ Loki │───────────────────┘
               └──────┘
```

| Service | Role |
|---|---|
| **telegraf** | SNMP poller + RouterOS REST collector, exports Prometheus metrics on `:9273` |
| **prometheus** | Scrape + alert rules (30d retention) |
| **alertmanager** | Alert routing |
| **grafana** | Dashboard + datasources (provisioned) |
| **loki** | Log storage |
| **promtail** | Optional syslog listener on `:1514` |
| **mikrotik-log-pusher** | Polls RouterOS logs via REST → Loki |

## 📡 What's Collected

<table>
<tr><td valign="top" width="50%">

**System**
- CPU, memory, disk, uptime
- Board, firmware, license, identity
- Health sensors (temp, fan, PoE)

**Network**
- Per-interface traffic (SNMP 64-bit counters)
- Errors, discards, link state, flap count
- ARP, bridge hosts, neighbors (CDP/LLDP)

**Wireless**
- Clients, signal, TX/RX rates, SSID, uptime

**Firewall & Conntrack**
- Per-rule bytes/packets
- Chain totals (filter, NAT, mangle, raw)
- Conntrack entries / max / IPv4 / IPv6

</td><td valign="top">

**Queues (QoS)**
- Simple + Tree queues: up/down bytes, packets, dropped, rate

**VPN**
- WireGuard peers (handshake age, rx/tx, connected)
- OVPN, PPP, IPsec sessions

**L3 & DHCP**
- Routes (active/static/dynamic/connected)
- DHCP leases + pool utilization
- DNS cache size/used

**PKI & Automation**
- Certificate days-until-expiry
- Scheduler run counts

**Logs**
- RouterOS logs via REST → Loki

</td></tr>
</table>

## 🚀 Quick Start

**Prerequisites**

- A small always-on host on the **same LAN as the router** — Raspberry Pi, mini-PC, NAS, spare laptop, etc.
- Docker Engine + Docker Compose installed on that host
- LAN reachability from host → router on `UDP/161` (SNMP) and `TCP/80` or `443` (REST)

### 1. Clone & configure

```bash
git clone <this-repo> mikrotik_monitoring
cd mikrotik_monitoring
cp .env.example .env
```

Edit `.env`:

```dotenv
TZ=UTC

MIKROTIK_HOST=192.168.88.1
MIKROTIK_DISPLAY_NAME=mikrotik

MIKROTIK_SNMP_VERSION=2
MIKROTIK_SNMP_COMMUNITY=monitoring-read

MIKROTIK_REST_SCHEME=http
MIKROTIK_REST_PORT=80
MIKROTIK_REST_USER=monitoring
MIKROTIK_REST_PASSWORD=change-me
MIKROTIK_REST_VERIFY_TLS=false

GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=change-me
```

### 2. Configure the router

See [RouterOS Configuration](#-routeros-configuration) below.

### 3. Launch

```bash
docker compose up -d --build
```

### 4. Open the UIs

| Service | URL |
|---|---|
| Grafana | <http://localhost:3000> |
| Prometheus | <http://localhost:9090> |
| Alertmanager | <http://localhost:9093> |
| Loki | <http://localhost:3100> |
| Telegraf metrics | <http://localhost:9273/metrics> |

## 🔧 RouterOS Configuration

### Create a monitoring user

The built-in `read` group is the safest and most reliable starting point — reduced custom groups often fail on `/rest/.../print`.

```routeros
/user/add name=monitoring group=read password="change-me"
```

### Enable REST (HTTP, LAN-only)

```routeros
/ip/service/set www disabled=no port=80 address=<MONITORING_HOST_IP>/32
/ip/service/set www-ssl disabled=yes
```

<details>
<summary>Prefer HTTPS?</summary>

```routeros
/ip/service/set www disabled=yes
/ip/service/set www-ssl disabled=no port=443 address=<MONITORING_HOST_IP>/32
```

- assign a valid server certificate first
- with self-signed TLS, keep `MIKROTIK_REST_VERIFY_TLS=false`

</details>

### Enable SNMP

```routeros
/snmp/set enabled=yes
/snmp/community/set [find default=yes] disabled=yes
/snmp/community/add name=monitoring-read addresses=<MONITORING_HOST_IP>/32 read-access=yes security=none
```

### Firewall lockdown (recommended)

```routeros
/ip/firewall/filter/add chain=input action=accept protocol=udp dst-port=161 src-address=<MONITORING_HOST_IP> comment="SNMP from monitoring"
/ip/firewall/filter/add chain=input action=accept protocol=tcp dst-port=80  src-address=<MONITORING_HOST_IP> comment="REST from monitoring"
```

<details>
<summary>Optional: remote syslog → Promtail</summary>

Logs already flow through REST polling; this is only needed if you prefer real-time syslog.

```routeros
/system/logging/action/add name=remoteloki target=remote remote=<MONITORING_HOST_IP> remote-port=1514 remote-protocol=tcp remote-log-format=syslog syslog-facility=daemon syslog-severity=auto syslog-time-format=bsd-syslog
/system/logging/add topics=info     action=remoteloki
/system/logging/add topics=warning  action=remoteloki
/system/logging/add topics=error    action=remoteloki
/system/logging/add topics=critical action=remoteloki
/system/logging/add topics=firewall action=remoteloki
/system/logging/add topics=wireless action=remoteloki
/system/logging/add topics=dhcp     action=remoteloki
```

</details>

<details>
<summary>Bonus: avoid 5 GHz DFS delays on home routers</summary>

```routeros
/interface/wifi/set [find name="wifi-5g"] channel.frequency=5180 channel.skip-dfs-channels=all
```

</details>

## ✅ Compatibility

**Works well**
- RouterOS v7 with `/rest` enabled
- Devices exposing SNMP `IF-MIB`
- hAP ax series and other modern boards
- `wifiwave2` / `/interface/wifi` devices

**Partial / model-dependent**
- Legacy `/interface/wireless` devices (basic client data only)
- Hardware sensors: PoE voltage/current/power, fan, CPU temperature
- CAPsMAN (collection not implemented)

> The dashboard adapts gracefully — sensor panels stay empty rather than break when a given board doesn't expose the value.

## 🔬 Validation

<details>
<summary><b>Prometheus target</b></summary>

Open <http://localhost:9090/targets> — `telegraf` should be `UP`.
</details>

<details>
<summary><b>Base metrics</b></summary>

```bash
curl -s http://localhost:9273/metrics | grep -E '^mikrotik_(system|probe|health_sensor|interface_)'
```
</details>

<details>
<summary><b>REST sanity check</b></summary>

```bash
curl -u monitoring:change-me \
  -X POST -H 'Content-Type: application/json' \
  http://<ROUTER_IP>/rest/system/resource/print -d '{}'
```
</details>

<details>
<summary><b>SNMP sanity check</b></summary>

```bash
docker run --rm alpine:3.20 sh -lc \
  "apk add --no-cache net-snmp-tools >/dev/null && snmpwalk -v2c -c monitoring-read <ROUTER_IP> .1.3.6.1.2.1.1.5.0"
```
</details>

<details>
<summary><b>Loki log flow</b></summary>

On the router:
```routeros
:log warning "grafana-test-log"
```

Query:
```bash
curl -G http://localhost:3100/loki/api/v1/query_range \
  --data-urlencode 'query={job="mikrotik-rest-log"}' \
  --data-urlencode "start=$(date -u -d '2 minutes ago' +%s%N)" \
  --data-urlencode "end=$(date -u +%s%N)"
```
</details>

## 📂 Repo Layout

```
.
├── docker-compose.yml
├── telegraf/
│   ├── telegraf.conf                        # SNMP tables + exec plugin
│   └── scripts/
│       ├── mikrotik_rest_collector.py       # REST → Influx line protocol
│       └── mikrotik_loki_log_pusher.py      # REST logs → Loki
├── prometheus/
│   ├── prometheus.yml
│   └── rules/mikrotik-alerts.yml            # 15 alert rules
├── grafana/
│   ├── dashboards/mikrotik-full.json        # the main dashboard
│   └── provisioning/                        # datasources + dashboard provider
├── alertmanager/alertmanager.yml
├── loki/loki-config.yml
└── promtail/promtail-config.yml
```

## 🧩 Extending

The collector is a single readable Python file — easy to add endpoints. Candidates for future work:

- CAPsMAN clients and registrations
- LTE / modem signal quality
- BGP / OSPF neighbor state
- Per-port PoE breakdown (multi-port boards)
- Wireless SNR, noise floor, frame retries

## 📚 References

- [MikroTik REST API](https://help.mikrotik.com/docs/spaces/ROS/pages/47579160/API)
- [MikroTik SNMP](https://help.mikrotik.com/docs/spaces/ROS/pages/8978519/SNMP)
- [MikroTik Services](https://help.mikrotik.com/docs/spaces/ROS/pages/103841820/Services)
- [Telegraf SNMP input](https://docs.influxdata.com/telegraf/v1/input-plugins/snmp/)
- [Telegraf exec input](https://docs.influxdata.com/telegraf/v1/input-plugins/exec/)
- [Telegraf Prometheus client output](https://docs.influxdata.com/telegraf/v1/output-plugins/prometheus_client/)

---

<p align="center"><sub>Built with 🧡 for RouterOS operators.</sub></p>
