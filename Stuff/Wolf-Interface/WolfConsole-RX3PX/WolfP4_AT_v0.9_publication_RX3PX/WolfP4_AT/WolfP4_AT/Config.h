#pragma once
// ESP32-P4 pin numbers, not header pin numbers.
#define WOLF_UART_RX 22
#define WOLF_UART_TX 23
#define WOLF_BOOT_BAUD 115200
#define WOLF_HIGH_BAUD 921600
#define WOLF_UART_RX_BUFFER 16384
#define WOLF_UART_TX_BUFFER 4096
#define WOLF_JOIN_TIMEOUT_MS 30000UL
#define WOLF_PAYLOAD_TIMEOUT_MS 2000UL
#define WOLF_SOCKET_TIMEOUT_MS 5000UL
// Original ESP_ATMod defaults to unauthenticated TLS. Keep wire compatibility.
// Set to 0 to reject SSL until you supply a trusted CA below.
#define WOLF_ALLOW_INSECURE_TLS 1
#define WOLF_TLS_CA_PEM ""

// 1 = use router DHCP DNS when available (recommended); 0 = use Wolf's DNS override.
#define WOLF_PREFER_DHCP_DNS 1
// USB or board's separate debug UART, never GPIO22/23.
#define WOLF_USB_DEBUG 1

// Recover only after a successful explicit CWJAP; CWQAP cancels recovery.
#define WOLF_RECOVER_AFTER_JOIN 1
#define WOLF_RECOVERY_TIMEOUT_MS 15000UL
#define WOLF_LOSS_GRACE_MS 1000UL
#define WOLF_SCAN_CHANNEL_MS 120UL
#define WOLF_SCAN_TIMEOUT_MS 3000UL
#define WOLF_SCAN_ATTEMPTS 2
#define WOLF_SCAN_RETRY_MS 200UL
#define WOLF_HEALTH_INTERVAL_MS 30000UL

// v0.4: conservative binary delivery and bounded AT network response.
#define WOLF_IPD_CHUNK 1024
#define WOLF_IPD_GAP_MS 1UL
#define WOLF_UART_STALL_MS 250UL
#define WOLF_LINE_TIMEOUT_MS 500UL
#define WOLF_NET_REPLY_MS 6500UL
#define WOLF_NET_TASK_STACK 16384
#define WOLF_TLS_HANDSHAKE_SEC 3

// v0.5: radio RPCs must never stall the UART command parser.
#define WOLF_RADIO_TASK_STACK 12288
#define WOLF_RADIO_INIT_MS 15000UL
#define WOLF_RADIO_OP_MS 4500UL
#ifndef WOLF_RADIO_PROBE_MS
#define WOLF_RADIO_PROBE_MS 0UL // no periodic AP RPC; enable only for diagnostics
#endif
#define WOLF_RESUME_BAUD_ON_SW_RESET 1
#define WOLF_NTP_RETRY_MS 60000UL
#define WOLF_VALID_EPOCH 1704067200LL
#define WOLF_HTTP_FIRST_MS 12000UL
#define WOLF_HTTP_IDLE_MS 8000UL

// v0.7 diagnostic mode: emulate AT+RST without restarting physical P4.
// Original ESP8266 restarts; set 0 only for comparison with the old bridge.
#ifndef WOLF_LOGICAL_AT_RESET
#define WOLF_LOGICAL_AT_RESET 1
#endif

// v0.9: bound ordinary HTTP polls, but retain the v0.8 image timeouts above.
// A duplicate CIPSTART may reclaim an unanswered small HTTP request earlier.
// These limits are trial defaults; tune using the measured Wolf retry interval.
#define WOLF_HTTP_SMALL_FIRST_MS 4000UL
#define WOLF_HTTP_SMALL_IDLE_MS 5000UL
#define WOLF_HTTP_SMALL_RETRY_MS 2500UL
