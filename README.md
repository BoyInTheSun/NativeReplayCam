# NativeReplayCam

English | [简体中文](README.zh-Hans.md)

NativeReplayCam is a Home Assistant custom integration (HACS-compatible) that
connects **multi-brand cameras and doorbells** and provides:

- **Live view** — RTSP/HLS through Home Assistant and low-latency WebRTC
  (via [go2rtc](https://github.com/AlexxIT/go2rtc))
- **Two-way audio** — talk back to the camera/doorbell speaker
- **Recording playback** — replay recordings from the device's own storage
  (ONVIF Replay / brand API) or from local files / an NVR export directory

## Supported devices

| Brand | Detection | Live view | Two-way audio | Playback |
|-------|-----------|-----------|---------------|----------|
| ONVIF generic (many brands) | automatic | RTSP | — | ONVIF Replay |
| Hikvision / EZVIZ (incl. NVR) | automatic | ISAPI RTSP | ISAPI TwoWayAudio | ISAPI ContentMgmt |
| Dahua / Amcrest / Imou (incl. NVR) | automatic | HTTP CGI RTSP | WebRTC backchannel | recordFinder CGI |
| TP-Link Tapo / Kasa | automatic | RTSP | — | ONVIF Replay |

Brand adapters are pluggable: see `custom_components/nativereplaycam/sdk/`.

### Recorders and multi-channel devices

Hikvision and Dahua **network video recorders (NVR/DVR)** are supported. When
the integration detects multiple channels it asks which channels to expose and
creates one `camera` entity per channel (e.g. `camera.channel_3`). Per-channel
services (`snapshot`, `ptz`, `start_talk`, `stop_talk`) accept an optional
`channel` field and otherwise follow the channel of the selected camera entity.

> TP-Link Tapo cameras expose RTSP only after a **Camera Account** has been
> created in the Tapo app (Tapo app → camera settings → Advanced → Camera
> Account). Snapshots fall back to ONVIF; two-way audio is not supported.

## Architecture

```
custom_components/nativereplaycam/
├── __init__.py        entry point & lifecycle
├── config_flow.py     UI setup + options flow
├── coordinator.py     runtime hub (ONVIF + brand SDK + go2rtc + replay)
├── camera.py          camera entity (RTSP/HLS + WebRTC offer/answer)
├── select.py          replay source selector
├── services.py        services.yaml handlers
├── diagnostics.py     redacted diagnostics
├── onvif/             async ONVIF client, replay, discovery
├── sdk/               brand adapters (base, registry, hikvision, dahua, tplink)
├── webrtc/            go2rtc REST client
├── replay/            playback sources (onvif, local)
└── translations/      en + zh-Hans
```

## Installation

### HACS (recommended)

1. Ensure [HACS](https://hacs.xyz) is installed.
2. Add this repository as a custom repository (category: *Integration*).
3. Install **NativeReplayCam** and restart Home Assistant.

### Manual

Copy `custom_components/nativereplaycam` into `<config>/custom_components/`
and restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & Services → Add Integration → NativeReplayCam**.
2. Enter the device **host/port** and **ONVIF username/password**. The brand
   (Hikvision / Dahua / TP-Link / generic ONVIF) is detected automatically and
   recorders expose a channel-selection step.
3. Use the **Options** flow to configure:
   - `go2rtc_url` — base URL of the go2rtc REST API (default
     `http://127.0.0.1:1984`). Required for WebRTC live view and two-way audio.
   - `stream_profile` — `main` (high quality) or `sub` (low bandwidth).
   - `replay_source` — `auto` (on-camera first, local fallback), `onvif` or
     `local`.
   - `recording_dir` — directory scanned for local recordings.
   - `enable_webrtc` — use WebRTC instead of HLS for live view.

> Run go2rtc as a separate Home Assistant add-on or container and make sure
> Home Assistant can reach its API.

## Entities

- `camera.<device>_camera` — live view (HLS or WebRTC), snapshot.
- `select.<device>_replay_source` — choose where replays are read from.

## Services

| Service | Description |
|---------|-------------|
| `nativereplaycam.snapshot` | Capture a JPEG snapshot. |
| `nativereplaycam.ptz` | Nudge a PTZ camera (`left/right/up/down/zoom_in/zoom_out`). |
| `nativereplaycam.start_talk` | Start two-way audio. |
| `nativereplaycam.stop_talk` | Stop two-way audio. |
| `nativereplaycam.start_replay` | Find and start playback for a time window. |
| `nativereplaycam.stop_replay` | Stop the active playback. |

## Development

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements_dev.txt
ruff check .                # lint
pytest                      # unit tests
```

## License

[MIT](LICENSE)
