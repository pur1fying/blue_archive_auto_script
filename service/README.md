# BAAS Service Mode Internals

`main.service.py` starts uvicorn with `service.app:app`. Keep that import path stable.

## Layout

- `service/android/` contains the Android HTTP routes, profile settings, display guard, lifecycle, plugin workers and archive updater. The four legacy `service.android_*` imports resolve lazily from `service/android/compat/`.
- `service/android/backend/` contains the embedded bootstrap and its helpers. Chaquopy packages this directory as `android_backend` for compatibility with existing applications. After installation the active backend supplies the adapters.
- `service/app.py`: FastAPI assembly, lifespan, CORS, and router registration.
- `service/api/http.py`: `/auth/remember`, `/auth/logout`, `/health`.
- `service/api/security.py`: websocket origin checks, handshake helpers, stream JSON helpers, and shared auth envelopes.
- `service/api/ws_control.py`: `/ws/control` authentication and password-control channel.
- `service/api/ws_sync.py`: `/ws/sync` config snapshot, patch, list, and filesystem push messages.
- `service/api/ws_provider.py`: `/ws/provider` logs, status, static snapshots, and provider requests.
- `service/api/ws_trigger.py` and `service/api/commands.py`: `/ws/trigger` command envelope and command dispatch.
- `service/api/ws_remote.py`: `/ws/remote` scrcpy websocket proxy.
- `service/context.py`: long-lived service dependencies.
- `service/runtime.py`: async-friendly facade over BAAS core runtime.
- `service/conf/manager.py`: config/resource persistence, patching, and filesystem watching.
- `service/conf/initializer.py`: config file creation and migration.
- `service/auth/`: authentication models, crypto helpers, encrypted channels, and `ServiceAuthManager`.
- `service/update/`: setup.toml I/O, update checks, CDK validation, and update execution.
- `service/remote/`: scrcpy client, jar asset, and websocket proxy lifecycle helpers.
- `service/types.py`: Pydantic message contracts shared by websocket routes.
- `service/utils/`: generic helpers such as JSON patch diffing and log queue forwarding.

## Compatibility Rules

- Do not rename `main.service.py`.
- Do not change `service.app:app`.
- Do not change the CLI flags `--host`, `--port`, `--reload`, or `--log-level`.
- Keep formal network contracts compatible for `/auth/remember`, `/auth/logout`, `/health`, `/ws/control`, `/ws/sync`, `/ws/provider`, `/ws/trigger`, and `/ws/remote`.
- `/ws/remote_test` was a debug-only endpoint and has been removed.
- `service.runtime` and `service.remote.scrcpy` are import-light; device-heavy dependencies load only when remote/device features are used.

## Testing

Task startup keeps the async command interface, but device initialization and
task execution run sequentially on the same worker, as in the original GUI.
Every single-task or scheduler launch initializes its device resources again;
a prior session's scheduler does not make thread-bound handles reusable.
Screenshot providers that expose `close()` are closed on that worker before it
exits. No compatibility injection is used for this lifecycle.

The start acknowledgement means the worker was launched. Initialization errors
are reported through the normal final failure status. A stop request is retained
through initialization, even if core initialization resets `flag_run`; it prevents
the task body from starting after initialization returns. An active worker keeps
the configuration occupied until it exits.

The managed `--shm-name BASE` transport supports Windows and Linux with the same
version 1 slot and packet layout. Linux desktop requires a 64-bit Python runtime
(x86_64/aarch64) and opens POSIX shared memory `/BASE` and
named semaphores `/BASE_{r2p,p2r}_{free,used}` plus `/BASE_stop`, all mode `0600`.
The creator owns resource names; attaching peers close handles without unlinking
them. After READY the creator may unlink names because both peers retain their
open mappings/handles. Stop and process exit cancel blocked readers, writers,
and inbound byte-budget waits. Linux uses pidfd when available and `/proc` state
and start time otherwise.

Run a basic import/compile check with:

```bash
python -m compileall -q service
```
