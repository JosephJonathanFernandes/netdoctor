# NetDoctor

**Layered Windows network diagnostics ("why is my internet slow?") paired with local throughput monitoring and speed testing.**

[![CI](https://github.com/JosephJonathanFernandes/netdoctor/actions/workflows/ci.yml/badge.svg)](https://github.com/JosephJonathanFernandes/netdoctor/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/JosephJonathanFernandes/netdoctor)](https://github.com/JosephJonathanFernandes/netdoctor/releases)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/GUI-PySide6-green.svg)](https://www.qt.io/)
[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

## Why Diagnosis First?

Most speed-test tools only give you download and upload numbers without explaining *where* a slowdown happens. NetDoctor checks four layers in sequence so you can see whether the bottleneck is your wireless link, router, DNS resolver, or upstream ISP:

1. **Wi-Fi / Local Link** — adapter link state and signal quality (`netsh` on Windows, with Location Services warning if blocked)
2. **Default Gateway** — router discovery (dual-stack IPv4 `ipconfig` / `route print`) and local gateway ICMP RTT
3. **DNS Resolution** — locale-independent `socket.getaddrinfo` lookup timing
4. **Upstream Internet** — locale-independent TCP/443 handshake RTT & jitter toward `1.1.1.1` (with ICMP traceroute & Path MTU checks in Diagnostics)

---

## Screenshots & Demo (Sample Data)

> All screenshots and the animated demo below were captured using representative sample telemetry data in an isolated test profile.

### Speed Test & Bufferbloat Demo (sample data)
![NetDoctor Speed Test Demo](docs/media/speed-test-demo.gif)

### Layered Diagnosis Dashboard & Health Checks (sample data)
| Dashboard — Layered Diagnosis (sample data) | Diagnostics — Layered Findings (sample data) |
|---|---|
| ![Dashboard Layered Diagnosis](docs/media/dashboard-diagnosis.png) | ![Diagnostics Layered View](docs/media/diagnostics-layered.png) |

### Live Network Monitor (sample data)
![Network Monitor](docs/media/monitor-hud.png)

---

## Download & Verify (Windows 10 / 11)

Grab the latest standalone `NetDoctor.exe` or portable archive from **[GitHub Releases](https://github.com/JosephJonathanFernandes/netdoctor/releases)**.

> [!WARNING]
> **Unsigned Executable Notice:** Pre-built `NetDoctor.exe` binaries are **unsigned** PyInstaller onefile builds. Windows SmartScreen or antivirus scanners may show a warning until verified or built from source.

Every official release includes `SHA256SUMS.txt`. Verify your download in PowerShell before running:

```powershell
Get-FileHash .\NetDoctor.exe -Algorithm SHA256
# Compare output against SHA256SUMS.txt from the same GitHub Release
```

---

## Verified Capabilities

- **4-Layer Fault Localization:** Pinpoints Wi-Fi signal vs. gateway reachability vs. DNS lookup speed vs. upstream internet latency in plain language (`app/services/diagnostics.py`).
- **Diagnostics Suite:** Reachability, default gateway ping, DNS resolution, latency/jitter/packet loss, `tracert` hop parser, TCP port 443 check, VPN/proxy & IPv6 dual-stack check, Path MTU probe, DNS Benchmark (UDP RFC 1035), and LAN device scan / Wake-on-LAN (`app/services/`).
- **Speed Test & Bufferbloat Grade:** Download, upload, idle latency, loaded latency (`download_latency_ms` / `upload_latency_ms`), and `A+`–`F` Bufferbloat grade using `speedtest-cli` (Apache-2.0 licensed package; Speedtest.net's service Terms of Service apply separately if distributed widely).
- **Network Monitor:** Real-time per-interface throughput (`psutil`) and latency chart, active socket/process table (`psutil.net_connections`), and always-on-top Mini Speed HUD (`Ctrl+M`).
- **Local History, Backup & Reports:** SQLite history (`%LOCALAPPDATA%\NetDoctor\netdoctor.db`), CSV/JSON export, HTML/PDF report generation (`fpdf2`), and SQLite backup/restore.
- **Desktop Integration & Headless CLI:** PySide6 system tray (`QSystemTrayIcon.showMessage`) alerts, `Ctrl+K` Command Palette, dark/light/high-contrast themes, and CLI subcommands (`python -m app.cli --help`).
- **SHA-256 Verified Auto-Updater:** `UpdaterService` refuses to stage updates unless the release provides a matching SHA-256 digest in `SHA256SUMS.txt` or release notes.

## Experimental / Setup-Dependent Features

- **Wi-Fi Channel Analyzer (`netsh wlan`):** Requires Windows Location Services enabled on Windows 11 24H2+ and relies on English `netsh` labels (`SSID`, `Signal`, `Channel`, `Radio type`).
- **Machine-Translated Locales (`es`, `fr`, `de`):** Qt translation files in `app/translations/` are machine-translated and have not been reviewed by native speakers.
- **Scheduled Background Speed Tests:** Configurable interval runner exists (`app/services/scheduler.py`), not yet long-term soak-tested across sleep/wake cycles.
- **Accessibility:** Keyboard shortcuts (`Ctrl+1`–`6`, `Ctrl+R`, `Ctrl+D`, `Ctrl+H`, `Ctrl+K`, `Ctrl+M`, `Ctrl+Q`) and accessible widget names are implemented, **not yet tested with screen readers** such as NVDA or JAWS.
- **Authenticode Code-Signing & Setup Installer:** `installer/netdoctor.iss` compiles a `.exe` installer via [Inno Setup](https://jrsoftware.org/isinfo.php) (not an `.msi`), and `scripts/code-sign.ps1` requires you to supply your own `.pfx` certificate.

---

## Quick Start (From Source)

```powershell
git clone https://github.com/JosephJonathanFernandes/netdoctor.git
cd netdoctor
python -m pip install -r requirements.txt
python main.py
```

Or double-click `run.bat` on Windows.

### Headless CLI

```powershell
python -m app.cli check
python -m app.cli dns-benchmark
python -m app.cli lan --quick
python -m app.cli run-test --save
python -m app.cli history
python -m app.cli stats
python -m app.cli export report.csv --format csv
python -m app.cli update
```

### Build Standalone EXE & Inno Setup Installer

```powershell
# Standalone single-file executable -> dist\NetDoctor.exe
python -m PyInstaller --noconfirm --clean NetDoctor.spec

# Optional Windows Setup (.exe) via Inno Setup 6+ -> installer\output\NetDoctor-Setup-2.1.0.exe
iscc installer/netdoctor.iss
```

## Technology Stack

- **Language:** Python 3.11+
- **GUI & Notifications:** PySide6 (`QSystemTrayIcon`, Qt QSS themes)
- **Storage:** SQLite (Python stdlib, schema v2)
- **Charts & Reports:** Matplotlib, `fpdf2`
- **Network & System Metrics:** `psutil`, `socket`, `speedtest-cli` (Apache-2.0), `requests`
- **Validation & Packaging:** Pydantic v2, PyInstaller, `pytest` + `pytest-qt`

## Running Tests

Tests run headlessly with mocked network calls (`QT_QPA_PLATFORM=offscreen` in CI):

```powershell
python -m pytest tests/ -v
```

## Data & Privacy

- All history, backups, and settings remain local on your machine (`%LOCALAPPDATA%\NetDoctor\`).
- Speed tests contact Speedtest.net mirrors directly; diagnostics query `1.1.1.1`, `8.8.8.8`, `one.one.one.one`, and optional public IP lookup (`ipinfo.io`).

## Documentation & Contributing

- [Architecture Overview](ARCHITECTURE.md) — module boundaries, threading model, and data flow
- [Changelog](CHANGELOG.md) — release history and notable changes
- [Contributing Guide](CONTRIBUTING.md) — development setup, code style, and PR workflow
- [Security Policy](SECURITY.md) — vulnerability reporting

## License

Licensed under the [MIT License](LICENSE). `speedtest-cli` is licensed separately under Apache-2.0; if you redistribute binaries broadly, also review Speedtest.net's own service Terms of Service.
