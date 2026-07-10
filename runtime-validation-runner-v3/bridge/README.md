# Runtime Validation Runner V3 Test Bridge

This bridge is a test-build-only C++/Qt integration surface for live runtime
validation. It must compile only with ENABLE_RVR_V3_TEST_BRIDGE and must be
excluded from release builds.

Boundary rules:

- compile only with ENABLE_RVR_V3_TEST_BRIDGE
- bind only to 127.0.0.1 or ::1
- require per-run token before JSON-RPC methods
- reject stale session and wrong window
- exclude bridge from release builds

The bridge token is per run and must be kept only in process memory. Do not
persist it to disk, logs, settings, crash reports, telemetry, or generated
artifacts. The in-memory token buffer must be overwritten before it is cleared.
This skeleton uses a best-effort volatile overwrite to avoid documenting
`clear()` as sufficient secret handling; a complete Qt integration should
replace that helper with the platform-approved secure-zero primitive available
to the application build.

Networking is not implemented in this skeleton. Any future implementation must
bind only to loopback addresses, authenticate the per-run token before handling
JSON-RPC methods, and enforce current session and window binding on every
action. Until networking is implemented, `startLoopback` validates that the
token is non-empty, stores it only transiently in memory, overwrites it, clears
all bridge state, and returns `false`.

Release-boundary verification:

```powershell
Select-String -Path bridge/README.md,bridge/TestBridge.h,bridge/TestBridge.cpp -Pattern ENABLE_RVR_V3_TEST_BRIDGE
```
