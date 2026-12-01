# GitHub release / forum announcement

## WolfP4_AT v0.9 RX3PX — ESP32-P4 Wi-Fi 6 bridge for UA3REO Wolf SDR

Development and hardware testing: **RX3PX Gennady**.

Experimental ESP01/ESP07 replacement for Wolf using ESP32-P4 and an external ESP32-C6 via ESP-Hosted. Emulates ESP_ATMod 0.5.2. UART1: GPIO22 RX, GPIO23 TX, 115200 to 921600 baud. No STM32 or C6 firmware changes.

Earlier hardware tests showed a persistent reset loop when CIPMUX was lost after logical AT+RST, followed by intermittent HTTP requests with no response despite Wi-Fi and SNTP remaining active. v0.8 retains CIPMUX; v0.9 adds per-socket HTTP timeout/reclaim and diagnostics. Nine desktop mock tests pass, including 30 simulated HTTP failures and recoveries. Long-duration hardware testing and target compilation of v0.9 remain pending. VOACAP HTTP 400 and the C6 version query timeout are unresolved.

Feedback welcome: board model, Arduino core and Hosted versions, anonymized log and TCP_HEALTH counters. Add the actual repository/release URL after publication. Review source redistribution rights and licensing before uploading. 73, RX3PX Gennady.
