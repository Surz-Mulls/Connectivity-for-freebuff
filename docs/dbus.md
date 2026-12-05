# Session D-Bus surface

The daemon exports `io.continuity.Daemon` at `/io/continuity/Daemon` on the **session** bus. It is
read-only and mirrors the same already-redacted snapshot as the Unix-socket IPC, so a second
consumer never needs a second state model.

## Methods on `io.continuity.Daemon`

Each returns a JSON string with UTF-8 content.

| Method | JSON value |
|---|---|
| `Snapshot()` | the complete `continuity.state/1` snapshot |
| `Devices()` | `devices` |
| `Transfers()` | `transfers` |
| `Clipboard()` | `clipboard` status (backend, direction, last result — never clipboard text) |
| `Dex()` | `dex` |
| `Privacy()` | `privacy` |
| `Diagnostics()` | `diagnostics` |

## Signal

`Changed(snapshot_json)` is emitted after every daemon event. It carries the same snapshot as
`Snapshot()`; consumers should still re-read after reconnecting because signals are not replayed.

## Availability

The service is started only when `DBUS_SESSION_BUS_ADDRESS` is set and a `MessageBus` connection can
be made. A headless server, a container without a session bus, or a missing `dbus-fast` package is
not fatal: startup records the reason in `snapshot["dbus"]`:

```json
{"available": false, "name": "io.continuity.Daemon", "path": "/io/continuity/Daemon",
 "error": "no DBUS_SESSION_BUS_ADDRESS in this session"}
```

No method can mutate trust, clipboard, files or privacy. Commands stay on the authenticated
Unix-socket IPC and `continuityctl`; this avoids a second privilege path.
