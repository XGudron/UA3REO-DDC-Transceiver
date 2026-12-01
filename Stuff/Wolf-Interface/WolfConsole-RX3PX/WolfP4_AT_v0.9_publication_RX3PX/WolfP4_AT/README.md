# WolfP4_AT v0.9 RX3PX

**ESP32-P4 + ESP32-C6 Wi-Fi 6 replacement bridge for ESP01/ESP07 in the UA3REO Wolf SDR transceiver.**

Development and hardware testing: **RX3PX Gennady**.

Release status: **experimental / pre-release** (2026-12-01). v0.9 is frozen for further testing, not a fully hardware-validated release. [Russian guide](README_RU.md) · [Host test results](docs/TEST_RESULTS.txt) · [Licensing notice](NOTICE.md).

## What it does

Emulates the ESP_ATMod 0.5.2 AT interface expected by Wolf, using UART1 (GPIO22 RX, GPIO23 TX), 115200 baud at startup and 921600 after negotiation. Supports Wi-Fi scan/join, IP/DNS, TCP transport, binary +IPD delivery and SNTP. Wolf itself requests cluster data, IONOGRAM, DAYNIGHT, TROPO, FOF2, PROPAGATION and other online services. This firmware does not implement a radio decoder or replace the STM32 firmware.

## Why v0.9

- v0.7: logical AT+RST avoids restarting the P4; a repeated join to the same network preserves a valid association.
- v0.8: preserves negotiated CIPMUX and session configuration across logical AT+RST, avoiding the persistent reset loop seen in v0.7.
- v0.9: recognizes HTTP request lines and bounds unanswered ordinary HTTP requests; releases a stalled socket rather than forcing a radio or physical reset. Preserves unread data and longer image-service deadlines. Non-HTTP TCP/Telnet is not subject to HTTP deadlines. Wolf initiates new requests; the bridge does not automatically replay HTTP requests.

| Deadline | Ordinary HTTP | Large/map requests |
| --- | ---: | ---: |
| First byte | 4000 ms | 12000 ms |
| Idle receive | 5000 ms | 8000 ms |
| Reclaim on duplicate CIPSTART | 2500 ms | 12000 ms |

The settings in `WolfP4_AT/Config.h` are trial defaults, not measured Wolf retry deadlines. HTTP request-line recognition requires the full line in one CIPSEND. Known map services and binary/jpeg query markers use the longer budget.

## Wiring and installation

| Wolf | ESP32-P4 |
| --- | --- |
| UART TX | GPIO22 (UART1 RX) |
| UART RX | GPIO23 (UART1 TX) |
| GND | GND |

Use compatible 3.3 V logic, verify the specific board pinout and use its documented supply. Avoid backfeeding when USB and the transceiver are connected. GPIO numbers are not physical header pin numbers.

A P4 board with supported external C6 Wi-Fi/ESP-Hosted firmware is required. Board settings must match the specific chip revision, flash and PSRAM. Previous project notes mention ESP32P4 Dev Module, P4 rev v1.3, Before v3.00 and Arduino-ESP32 3.3.13; compatibility with all boards or core versions is not verified.

1. Open `WolfP4_AT/WolfP4_AT.ino` in Arduino IDE. Select the correct board, settings and port. Upload to P4 only.
2. Open the separate system/USB log port at 115200 before starting Wolf. Look for `[BOOT] WolfP4_AT 0.9`.
3. Configure Wi-Fi in Wolf. Check cluster data, repeated Refresh, menu exit, maps and UTC time. Run for 60–120 minutes with the log enabled.
4. Check `[HTTP] TIMEOUT`, `[HTTP] RECLAIM`, `[NET] close`, `[TCP_HEALTH]`, `[RESET]`, and subsequent HTTP 200 responses. Do not share passwords or station identifiers in logs.

Arduino CLI build scripts are included for macOS/Linux and Windows; override FQBN for your board if needed. No compiled binary is supplied. `HostedCheck/HostedCheck.ino` is an independent scan/optional LAN TCP test; use `HostedCheck/LocalConfig.h` and `tools/serve_test.py` for local tests only.

## Evidence and known issues

Previous hardware logs: v0.7 achieved 19 successful scans, repeated IONOGRAM downloads and no Wi-Fi reconnects in a seven-minute run; a later run revealed a logical-reset/CIPMUX loop. v0.8 preserved CIPMUX and restored HTTP traffic after failures, but repeated unanswered TCP requests still occurred. v0.9 has passed nine desktop C++ mock tests, including 30 silent HTTP poll failure/recovery cycles, 60 simulated scans and a 262189-byte binary transfer. These are not hardware measurements of v0.9. Long-duration hardware results and a target build are still pending.

Known issues: VOACAP returned HTTP 400 in earlier tests; the original reason for missing HTTP replies is not established. ESP-Hosted version query may time out (`host=2.13.1 C6=0.0.0`); the actual C6 version is unknown, not necessarily incompatible. Neither STM32 nor C6 firmware is changed. Do not flash an arbitrary C6 image.

Security: `WOLF_ALLOW_INSECURE_TLS=1` permits TLS without peer verification for legacy compatibility. Configure a trusted CA and disable insecure TLS for protected use. Plain HTTP is not encrypted. See NOTICE before distributing source code. No upstream firmware binaries, raw station logs or credentials are included here.

## Test

Run `bash tests/run_host_tests.sh` with a C++17 compiler. All nine host tests passed again during packaging. They use Arduino mocks; they do not prove physical UART, SDIO or radio reliability.

## Related projects

- [UA3REO Wolf](https://github.com/XGudron/UA3REO-DDC-Transceiver)
- [ESP_ATMod](https://github.com/JiriBilek/ESP_ATMod)
- [Espressif ESP-Hosted MCU](https://github.com/espressif/esp-hosted-mcu)

Search terms: Wolf SDR ESP32-P4 ESP32-C6 Wi-Fi 6 ESP01 ESP07 ESP_ATMod 0.5.2 Wrong ESP FW Version AT+GMR CIPMUX AT+RST CIPSTART already connected GPIO22 GPIO23 RX3PX.

If cloning a repository without `HostedCheck/LocalConfig.h`, copy `HostedCheck/LocalConfig.example.h` to that filename. Keep real credentials out of version control.
