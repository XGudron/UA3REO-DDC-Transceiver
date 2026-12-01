# Changelog

## v0.9 — 2026-12-01 (pre-release)
- HTTP first-byte/idle deadlines for ordinary HTTP polls; bounded reclaim on duplicate CIPSTART.
- Preserve pending receive data, longer map deadlines, and non-HTTP/Telnet behavior.
- Add TCP_HEALTH and close reasons; track first-byte latency and heap before/after socket close.
- Preserve v0.8 logical reset settings; no STM32/C6 update.
- Nine host mock tests pass; target compilation and extended hardware testing pending.

## v0.8
- Preserve CIPMUX and session settings across logical AT+RST.
- Add CIPSTART/CIPCLOSE rejection diagnostics; hardware logs show recovery, but intermittent HTTP failures remain.

## v0.7
- Logical reset, same-network join without disconnect, improved diagnostics and stale-operation cleanup.
- Hardware testing found later reset loop, fixed in v0.8. Retained as historical baseline, not a final stable release.
