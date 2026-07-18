# Anker Solix Prometheus Exporter

A [Prometheus](https://prometheus.io/) exporter for Anker Solix power stations
(developed and tested against the **Anker SOLIX F3800**). It connects to the
Anker cloud and streams **real-time metrics over MQTT**, falling back to cloud
polling if MQTT is unavailable, and exposes them on a `/metrics` endpoint for
Prometheus to scrape.

Built on top of the excellent
[`anker-solix-api`](https://github.com/thomluther/anker-solix-api) library,
which does the heavy lifting of authentication, the cloud API, and the MQTT
transport.

> **Note:** There is no official local API for these devices. This exporter
> talks to Anker's cloud using your account credentials, the same way the
> Anker app does. See [Caveats](#caveats).

## Metrics

All metrics are labeled with `device_sn` and `device_name`, so multiple
devices on one account are exported side by side.

| Metric | Description |
|--------|-------------|
| `anker_temperature_celsius` | Device temperature |
| `anker_ac_input_power_watts` | AC charging (input) power |
| `anker_dc_input_power_watts` | Solar / DC input power |
| `anker_ac_output_power_watts` | AC output power |
| `anker_dc_output_power_watts` | DC output power |
| `anker_battery_soc_percent` | Battery state of charge (0–100%) |
| `anker_battery_soh_percent` | Battery state of health |
| `anker_battery_charge_watts` | Power flowing into the battery |
| `anker_battery_discharge_watts` | Power flowing out of the battery |
| `anker_charged_energy_wh` | Total energy charged (Wh) |
| `anker_discharged_energy_wh` | Total energy discharged (Wh) |

## Quick start (Docker Compose)

```bash
git clone https://github.com/ewr/anker-solix-prometheus-exporter.git
cd anker-solix-prometheus-exporter

cp .env.example .env
# edit .env with your Anker account email/password

docker compose up -d --build
curl http://localhost:9091/metrics
```

Then point Prometheus at it:

```yaml
scrape_configs:
  - job_name: 'anker'
    static_configs:
      - targets: ['anker-exporter:9091']   # or host:9091
```

## Running without Docker

Requires Python 3.12+ and `git` (pip clones `anker-solix-api` from GitHub).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export ANKER_EMAIL="you@example.com"
export ANKER_PASSWORD="..."
python exporter.py
```

## Configuration

Configuration is entirely via environment variables (or a `.env` file when
using Docker Compose):

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `ANKER_EMAIL` | yes | — | Anker account email |
| `ANKER_PASSWORD` | yes | — | Anker account password |
| `ANKER_COUNTRY` | no | `US` | Account region country code |
| `EXPORTER_PORT` | no | `9091` | Port for the `/metrics` endpoint |
| `UPDATE_INTERVAL` | no | `60` (MQTT) / `30` (cloud-only) | Cloud refresh interval, seconds |
| `LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

## How it works

1. Authenticates to the Anker cloud (with exponential-backoff retry).
2. Enumerates the devices on your account.
3. For MQTT-capable devices, opens an MQTT session and updates gauges in real
   time as messages arrive.
4. In parallel, periodically refreshes cloud data so slower-changing fields
   (energy totals, SoH) stay current.
5. If MQTT can't be established, it degrades gracefully to cloud-only polling.

## Grafana dashboard

A ready-made dashboard is included at
[`dashboards/anker-f3800.json`](dashboards/anker-f3800.json) — import it in
Grafana (it expects a Prometheus datasource).

## Caveats

- **Cloud, not local.** This uses your Anker account credentials against
  Anker's cloud. Treat `.env` as a secret; it is gitignored by default.
- **One session at a time.** Heavy simultaneous use of the same account in the
  Anker app can cause auth-token conflicts. A dedicated account (shared to your
  devices) is the most reliable setup.
- **Rate limiting.** Repeated failed logins can get the account temporarily
  rate-limited by Anker — back off and retry.
- **Field mapping.** Metric field names were mapped from observed F3800 MQTT
  and cloud payloads. Other Solix models may expose different fields; PRs to
  extend the mapping in `update_metrics()` are welcome.

## Credits

- [`anker-solix-api`](https://github.com/thomluther/anker-solix-api) by
  thomluther — the underlying library.

## License

[MIT](LICENSE)
