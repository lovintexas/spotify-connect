# Spotify Connect for eisy / IoX (initial test build v0.1.0)

This plugin controls a separately running Soloist Spotify Connect player using Soloist's localhost WebSocket `ctl` interface. It **does not start or stop** Soloist or PulseAudio and **does not need Spotify credentials**.

## Prerequisites

- eisy with Python 3 and `udi-interface>=3.0.0`.
- Soloist already running and reachable at `127.0.0.1:8771`.
- Existing Soloist Linux loader and shared libraries accessible to the plugin's restricted OS user.
- FreeBSD Linux compatibility module and linprocfs configured as required for Soloist.

## Files

- `spotify_connect.py`: plugin entry point, controller and Soloist CLI adapter.
- `spotify_startup.py`: profile/node registration synchronization.
- `profile/`: IoX definitions, editors, and labels.
- `server.json`, `requirements.txt`, `install.sh`: plugin metadata and installer.

## Custom parameters (optional)

- `soloist_binary` (default `/home/admin/spotify-soloist/runtime/soloist`)
- `soloist_loader` (default `/home/admin/spotify-soloist/runtime/lib/ld-linux-x86-64.so.2`)
- `soloist_libdir` (default `/home/admin/spotify-soloist/runtime/lib`)
- `soloist_ws` (default `127.0.0.1:8771`; localhost only)

## IoX controller drivers

| Driver | Meaning |
|---|---|
| ST | Soloist reachable (0/1) |
| GV1 | Playback: 0 stopped/unknown, 1 paused, 2 playing |
| GV2 | Volume percentage |
| GV3 | Active device (0/1) |
| GV4 | Shuffle (0/1) |
| GV5 | Repeat: 0 off, 1 context, 2 track |
| GV6 | Track position, seconds |
| GV7 | Track duration, seconds |

Commands: Play, Pause, Next, Previous, Activate, Deactivate, Set Volume, Seek (seconds), Set Shuffle, Set Repeat, Query.

## Metadata limitation

Soloist supplies title, artist, album, context and track URI. The plugin parses these into `last_metadata` internally, but **does not expose text strings as IoX drivers** in this initial version. IoX standard node drivers are numeric; adding a separate text interface or supported string-variable integration needs a subsequent design choice. No metadata web UI is included yet.

## Deployment

This is a **source package**, not a one-click Store installation. To test it, add/register the plugin through your normal eisy development/plugin installation workflow, with `server.json` as its metadata and this directory as its source. The installed runtime is distinct from your home-directory development checkout; editing source files alone does not update an installed plugin.

Before enabling the plugin, test the CLI as the plugin OS user once the slot is known. Example (replace `plugin_N`):

```sh
sudo -u plugin_N /home/admin/spotify-soloist/runtime/lib/ld-linux-x86-64.so.2 --library-path /home/admin/spotify-soloist/runtime/lib /home/admin/spotify-soloist/runtime/soloist ctl status --ws 127.0.0.1:8771
```

The plugin only makes localhost control requests and does not read `/home/admin/spotify-soloist/data` or `/tmp/pipewire-admin`.

## Notes

- Polling runs every 5 seconds as configured in `server.json`. Each poll starts one short-lived Soloist CLI process; this is a straightforward first version, not a persistent WebSocket client.
- If Soloist is unreachable, ST becomes 0 and errors are rate-limited in the log.
- The plugin doesn't handle boot startup of Soloist/PulseAudio. Configure that separately and test after a reboot.
- Test this build on a development slot before publishing. Profile and command behavior can vary across IoX/eisy firmware versions.
