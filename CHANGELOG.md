# Changelog

All notable changes to **NetDoctor** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.1.0] - 2026-12-12

### Added
- **4-Layer Diagnosis-First UX:** Sequential fault localization across Wi-Fi/Local Link, Default Gateway, DNS Resolution, and Upstream Internet.
- **Bufferbloat Grading:** Loaded latency measurement (`download_latency_ms`, `upload_latency_ms`) with `A+`–`F` grading.
- **SHA-256 Verified Auto-Updater:** `UpdaterService` verifies release binaries against `SHA256SUMS.txt` before staging updates.
- **Headless CLI:** Subcommands for `check`, `dns-benchmark`, `lan`, `run-test`, `history`, `stats`, `export`, and `update`.
- **Pro Diagnostics & Monitoring:** ICMP traceroute hop parser, Path MTU probe, DNS Benchmark (UDP RFC 1035), LAN device scanner & Wake-on-LAN, and always-on-top Mini Speed HUD (`Ctrl+M`).

### Fixed
- Windows 11 24H2+ `netsh wlan` Location Services warning and locale-independent gateway/DNS/TCP checks.
- CI `QThread` teardown stability in headless `QT_QPA_PLATFORM=offscreen` runs.

## [2.0.0] - 2026-12-01

### Added
- PySide6 desktop UI with dark, light, and high-contrast themes, `Ctrl+K` Command Palette, and system tray alerts.
- Local SQLite history (`schema v2`), CSV/JSON export, HTML/PDF report generation (`fpdf2`), and database backup/restore.
- Standalone PyInstaller build (`NetDoctor.exe`) and Inno Setup installer (`installer/netdoctor.iss`).
