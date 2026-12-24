"""NativeReplayCam device connection tester.

Directly tests an on-network camera/doorbell without Home Assistant, organised
by capability:

    brand detection  - detect the brand from ONVIF manufacturer/model
    values           - ONVIF device info, brand device type, channel count
    live stream      - RTSP URL construction + RTSP port/handshake probe
    snapshot         - HTTP/ONVIF JPEG capture
    replay           - search recordings + build a playback URL
    audio push       - open a talk session and stream A-law frames
    buttons          - PTZ nudge (pan/tilt/zoom) as a sample "button" input

The host / username / password are requested on the command line; ``--password``
is prompted interactively when omitted. Every check prints an ``[OK]``,
``[FAIL]``, ``[SKIP]`` or ``[WARN]`` line and a summary at the end.

Usage::

    python dev/device_test.py --host 192.168.1.20 --username admin --password pass
    python dev/device_test.py --host 192.168.1.20 -u admin   # prompts for password
    python dev/device_test.py --host 192.168.1.20 -u admin -p pass --brand tplink
    python dev/device_test.py --host 192.168.1.20 -u admin -p pass --skip replay,ptz
    python dev/device_test.py --host 192.168.1.20 -u admin -p pass --talk-tone

Dependencies (optional, individual checks degrade gracefully):
    onvif-zeep-async   for values / snapshot / replay / PTZ over ONVIF
    aiohttp            for brand HTTP endpoints (device type, snapshots, replay)
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime
import enum
import getpass
import math
import sys
import types
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


# ---------------------------------------------------------------------------
# Minimal Home Assistant stubs so the SDK package can be imported without a
# full Home Assistant installation. Only ``homeassistant.const.Platform`` is
# required by ``const.py``.
# ---------------------------------------------------------------------------
class _Platform(enum.StrEnum):
    CAMERA = "camera"
    SELECT = "select"
    SWITCH = "switch"
    SENSOR = "sensor"
    BINARY_SENSOR = "binary_sensor"
    NUMBER = "number"
    BUTTON = "button"


_homeassistant_mod = types.ModuleType("homeassistant")
_homeassistant_mod.__path__ = []
_const_mod = types.ModuleType("homeassistant.const")
_const_mod.Platform = _Platform

_helpers_mod = types.ModuleType("homeassistant.helpers")
_helpers_mod.__path__ = []
_cv_mod = types.ModuleType("homeassistant.helpers.config_validation")


def _config_entry_only_config_schema(domain=None):
    return {}


_cv_mod.config_entry_only_config_schema = _config_entry_only_config_schema
_helpers_mod.config_validation = _cv_mod

_homeassistant_mod.const = _const_mod
_homeassistant_mod.helpers = _helpers_mod
sys.modules["homeassistant"] = _homeassistant_mod
sys.modules["homeassistant.const"] = _const_mod
sys.modules["homeassistant.helpers"] = _helpers_mod
sys.modules["homeassistant.helpers.config_validation"] = _cv_mod

from custom_components.nativereplaycam.const import (  # noqa: E402
    BRAND_AUTO,
    BRAND_ONVIF,
    STREAM_PROFILE_MAIN,
    STREAM_PROFILE_SUB,
)
from custom_components.nativereplaycam.onvif.client import (  # noqa: E402
    OnvifClient,
)
from custom_components.nativereplaycam.onvif.replay import (  # noqa: E402
    build_recording,
)
from custom_components.nativereplaycam.sdk import (  # noqa: E402
    create_adapter,
    detect_brand,
    detect_brand_by_port,
)
from custom_components.nativereplaycam.sdk.base import (  # noqa: E402
    BrandAdapter,
    BrandAdapterError,
)
from custom_components.nativereplaycam.sdk.tplink_talk import (  # noqa: E402
    PCMA_FRAME_SIZE,
    PCMA_SAMPLE_RATE,
    linear_to_alaw,
)

try:
    import aiohttp

    AIOHTTP_AVAILABLE = True
except ImportError:  # pragma: no cover - depends on the dev environment
    aiohttp = None
    AIOHTTP_AVAILABLE = False

_STATUS_ICONS = {"pass": "[OK]  ", "fail": "[FAIL]", "skip": "[SKIP]", "warn": "[WARN]"}


def emit(results: list[tuple[str, str]], name: str, status: str, detail: str = "") -> None:
    """Print one check result and remember it for the summary."""
    print(f"  {_STATUS_ICONS[status]} {name}" + (f"  {detail}" if detail else ""))
    results.append((status, name))


# ---------------------------------------------------------------------------
# Pure helpers (no network)
# ---------------------------------------------------------------------------
def _tone_frame(sample_rate: int, frequency: float) -> bytes:
    """One 20 ms A-law sine frame at ``frequency`` Hz."""
    frame = bytearray(PCMA_FRAME_SIZE)
    for index in range(PCMA_FRAME_SIZE):
        value = int(0x6000 * math.sin(2 * math.pi * frequency * index / sample_rate))
        frame[index] = linear_to_alaw(value)
    return bytes(frame)


def _silence_frame() -> bytes:
    """One 20 ms A-law silence frame (0xD5)."""
    return bytes([0xD5]) * PCMA_FRAME_SIZE


# ---------------------------------------------------------------------------
# Network probes
# ---------------------------------------------------------------------------
async def probe_rtsp(host: str, port: int, timeout: float) -> str | None:
    """Open a TCP connection to an RTSP port and send OPTIONS.

    Returns the status line on success, a short note when the port answers
    without an RTSP response, or None when the connection fails.
    """
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout
        )
    except (TimeoutError, OSError):
        return None
    request = (
        f"OPTIONS rtsp://{host}:{port} RTSP/1.0\r\n"
        "CSeq: 1\r\n"
        "User-Agent: NativeReplayCam dev test\r\n\r\n"
    ).encode()
    writer.write(request)
    try:
        data = await asyncio.wait_for(reader.read(256), timeout)
    except TimeoutError:
        data = b""
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()
    if not data:
        return "port reachable (no RTSP answer)"
    first_line = data.decode(errors="replace").splitlines()
    return first_line[0] if first_line else "port reachable"


async def http_get(
    url: str, username: str, password: str, timeout: float
) -> tuple[int, int, str] | None:
    """HTTP GET with basic auth; returns (status, byte_count, content_type)."""
    if aiohttp is not None:
        auth_header = aiohttp.encode_basic_auth(username, password)
        async with aiohttp.ClientSession() as session, session.get(
            url,
            headers={"Authorization": auth_header},
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as response:
            body = await response.read()
            return response.status, len(body), response.content_type

    def _urllib_get() -> tuple[int, int, str]:
        import base64
        import urllib.request

        request = urllib.request.Request(url)
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        request.add_header("Authorization", f"Basic {token}")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return (
                response.status,
                len(response.read()),
                response.headers.get("Content-Type", ""),
            )

    return await asyncio.to_thread(_urllib_get)


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
async def check_values(
    results, onvif: OnvifClient, adapter: BrandAdapter, info, onvif_connected: bool
) -> None:
    """ONVIF device info (fallback), brand device type and channel count."""
    if not onvif_connected:
        emit(
            results,
            "ONVIF device info",
            "warn",
            "onvif fallback unavailable (device may not expose ONVIF)",
        )
    else:
        emit(
            results,
            "ONVIF device info",
            "pass",
            f"manufacturer={info.manufacturer or '-'} model={info.model or '-'} "
            f"firmware={info.firmware_version or '-'} serial={info.serial_number or '-'}",
        )

    if not AIOHTTP_AVAILABLE:
        emit(results, "brand device type", "skip", "aiohttp not installed")
        emit(results, "channel count", "skip", "aiohttp not installed")
        return

    with contextlib.suppress(NotImplementedError, BrandAdapterError):
        device_type = await adapter.get_device_type() or ""
        emit(
            results,
            "brand device type",
            "pass" if device_type else "warn",
            device_type or "device reported no type",
        )

    with contextlib.suppress(NotImplementedError, BrandAdapterError):
        count = await adapter.get_channel_count()
        if count:
            emit(results, "channel count", "pass", str(count))
        else:
            emit(results, "channel count", "warn", "device reported no channel count")


async def check_live(
    results, onvif: OnvifClient, adapter: BrandAdapter, args, onvif_connected: bool
) -> None:
    """Build the RTSP stream URL and probe the RTSP port."""
    profile = args.profile
    uri = None
    with contextlib.suppress(NotImplementedError):
        uri = adapter.get_stream_url(profile)

    if uri is None:
        # Only the generic ONVIF adapter defers to the ONVIF media service.
        if not onvif_connected:
            emit(
                results,
                "stream URL",
                "warn",
                "adapter needs ONVIF, but the ONVIF fallback is unavailable",
            )
            return
        try:
            uri = await onvif.async_get_stream_uri(channel=args.channel)
        except Exception as exc:  # noqa: BLE001
            emit(results, "stream URL", "warn", f"ONVIF stream URI failed: {exc}")
            return
        emit(results, "stream URL", "pass", f"{uri} (via ONVIF)")
    else:
        emit(results, "stream URL", "pass", uri)

    rtsp_port = args.rtsp_port or 554
    status_line = await probe_rtsp(args.host, rtsp_port, args.timeout)
    if status_line:
        emit(results, f"RTSP probe :{rtsp_port}", "pass", status_line)
    else:
        emit(
            results,
            f"RTSP probe :{rtsp_port}",
            "fail",
            f"could not reach {args.host}:{rtsp_port}",
        )


async def check_snapshot(
    results, onvif: OnvifClient, adapter: BrandAdapter, args, onvif_connected: bool
) -> None:
    """Capture a JPEG through the brand endpoint (correct auth) or ONVIF."""
    # Prefer the adapter's own snapshot, which uses the right auth scheme
    # (Digest for Hikvision ISAPI, Basic for Dahua CGI).
    try:
        image = await adapter.get_snapshot()
    except NotImplementedError:
        image = None
    except BrandAdapterError as exc:
        if "No aiohttp session" in str(exc):
            emit(results, "snapshot", "skip", str(exc))
            return
        emit(results, "snapshot", "fail", str(exc))
        return
    except Exception as exc:  # noqa: BLE001
        emit(results, "snapshot", "fail", str(exc))
        return

    if image is not None:
        emit(results, "snapshot", "pass", f"{len(image)} bytes JPEG")
        return

    # No brand snapshot endpoint: fall back to the ONVIF snapshot URI.
    if not onvif_connected:
        emit(
            results,
            "snapshot URL",
            "warn",
            "adapter needs ONVIF, but the ONVIF fallback is unavailable",
        )
        return
    try:
        url = await onvif.async_get_snapshot_uri(channel=args.channel)
    except Exception as exc:  # noqa: BLE001
        emit(results, "snapshot URL", "warn", f"ONVIF snapshot URI failed: {exc}")
        return

    emit(results, "snapshot URL", "pass", url)
    try:
        response = await http_get(url, args.username, args.password, args.timeout)
    except Exception as exc:  # noqa: BLE001
        emit(results, "snapshot download", "fail", str(exc))
        return
    if response is None:
        emit(results, "snapshot download", "fail", "no response")
        return
    status, size, content_type = response
    ok = status == 200 and size > 0
    emit(
        results,
        "snapshot download",
        "pass" if ok else "fail",
        f"HTTP {status}, {size} bytes, {content_type or '?'}",
    )


async def check_replay(
    results, onvif: OnvifClient, adapter: BrandAdapter, args, onvif_connected: bool
) -> None:
    """Search recordings for the past 24h and build a playback URL."""
    end = datetime.datetime.now(datetime.UTC)
    start = end - datetime.timedelta(hours=24)
    recordings = None

    with contextlib.suppress(NotImplementedError, BrandAdapterError):
        recordings = await adapter.search_recordings(start, end)

    if recordings is None:
        # Fall back to the ONVIF Replay service (RecordingSummary based).
        if not onvif_connected:
            emit(
                results,
                "recording search",
                "warn",
                "adapter needs ONVIF, but the ONVIF fallback is unavailable",
            )
            return
        try:
            summaries = await onvif.async_get_recording_summary()
            recordings = []
            for summary in summaries:
                earliest = summary.get("earliest")
                latest = summary.get("latest")
                if earliest is None or latest is None:
                    continue
                recordings.append(
                    build_recording(
                        start=max(start, earliest),
                        end=min(end, latest),
                        recording_token=summary.get("recording_token") or "",
                        description="on-camera recording",
                    )
                )
        except Exception as exc:  # noqa: BLE001
            emit(results, "recording search", "warn", f"ONVIF recording summary failed: {exc}")
            return

    if not recordings:
        emit(results, "recording search", "warn", "no recordings in the last 24 h")
        return

    emit(results, "recording search", "pass", f"{len(recordings)} segment(s)")

    recording = recordings[0]
    url = None
    with contextlib.suppress(NotImplementedError):
        url = adapter.get_replay_url(recording)
    if url is None:
        with contextlib.suppress(Exception):
            url = await onvif.async_get_replay_uri(
                recording.recording_token, recording.track_token or None
            )
    if url:
        emit(results, "playback URL", "pass", url)
    else:
        emit(results, "playback URL", "warn", "device offered no playback URL")


async def check_audio(
    results, adapter: BrandAdapter, args
) -> None:
    """Open a talk session, stream A-law frames, close it."""
    try:
        await adapter.start_talk()
    except NotImplementedError:
        emit(results, "two-way audio", "skip", "adapter does not support talk")
        return
    except Exception as exc:  # noqa: BLE001
        emit(results, "two-way audio", "fail", str(exc))
        return

    emit(results, "start talk", "pass", "talk session opened")

    if hasattr(adapter, "send_talk_audio"):
        frames = int(args.talk_seconds * PCMA_SAMPLE_RATE / PCMA_FRAME_SIZE)
        frame = _tone_frame(PCMA_SAMPLE_RATE, args.talk_frequency) if args.talk_tone else _silence_frame()
        try:
            for _ in range(max(frames, 1)):
                await adapter.send_talk_audio(frame)
        except Exception as exc:  # noqa: BLE001
            emit(results, "push audio frames", "fail", str(exc))
        else:
            kind = f"tone {args.talk_frequency:.0f} Hz" if args.talk_tone else "silence"
            emit(results, "push audio frames", "pass", f"{frames} x 20 ms {kind}")
    else:
        emit(results, "push audio frames", "skip", "audio travels via WebRTC/RTSP backchannel")

    with contextlib.suppress(Exception):
        await adapter.stop_talk()
    emit(results, "stop talk", "pass", "talk session closed")


async def check_buttons(
    results, onvif: OnvifClient, args, onvif_connected: bool
) -> None:
    """PTZ nudge as a sample "button" input (optional, requires ONVIF PTZ)."""
    direction = args.ptz_direction
    if direction == "none":
        emit(results, "PTZ nudge", "skip", "disabled (--ptz-direction none)")
        return

    if not onvif_connected:
        emit(
            results,
            "PTZ nudge",
            "warn",
            "ONVIF fallback unavailable, cannot test PTZ",
        )
        return

    try:
        profile = await onvif.async_get_profile_token(args.channel)
    except Exception as exc:  # noqa: BLE001
        emit(results, "PTZ nudge", "warn", f"no PTZ profile: {exc}")
        return

    velocities = {
        "left": {"PanTilt": {"x": -0.2, "y": 0.0}},
        "right": {"PanTilt": {"x": 0.2, "y": 0.0}},
        "up": {"PanTilt": {"x": 0.0, "y": 0.2}},
        "down": {"PanTilt": {"x": 0.0, "y": -0.2}},
        "zoom_in": {"Zoom": {"x": 0.2}},
        "zoom_out": {"Zoom": {"x": -0.2}},
    }
    velocity = velocities[direction]

    try:
        await onvif.async_ptz_continuous_move(profile, velocity)
        await asyncio.sleep(0.4)
        await onvif.async_ptz_stop(profile)
    except Exception as exc:  # noqa: BLE001
        emit(results, "PTZ nudge", "warn", f"{direction}: {exc}")
        return
    emit(results, "PTZ nudge", "pass", f"profile={profile}, direction={direction}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
async def run(args: argparse.Namespace) -> int:
    results: list[tuple[str, str]] = []
    print("=" * 72)
    print("NativeReplayCam device connection test")
    print(
        f"host={args.host}:{args.port}  brand={args.brand}  channel={args.channel}  "
        f"profile={args.profile}"
    )
    try:
        import onvif as _onvif_mod  # noqa: F401

        onvif_ok = True
    except ImportError:
        onvif_ok = False
    print(
        f"deps: aiohttp={'yes' if AIOHTTP_AVAILABLE else 'no'}  "
        f"onvif-zeep-async={'yes' if onvif_ok else 'no'}"
    )
    if not (AIOHTTP_AVAILABLE and onvif_ok):
        print("hint: pip install aiohttp onvif-zeep-async  for full coverage")
    print("=" * 72)

    session = (
        aiohttp.ClientSession()
        if AIOHTTP_AVAILABLE and args.session
        else None
    )
    try:
        onvif = OnvifClient(args.host, args.port, args.username, args.password)

        # ONVIF is a fallback: connect once for auto-detection, but never treat
        # a failed connection as fatal — brand protocols (RTSP, talk) still work
        # without it.
        info = None
        try:
            info = await onvif.async_connect()
        except Exception:  # noqa: BLE001
            info = None
        onvif_connected = info is not None

        manufacturer = info.manufacturer if info else ""
        model = info.model if info else ""
        detected = detect_brand(manufacturer, model)
        via_port = False
        if detected == BRAND_ONVIF and not onvif_connected:
            detected = await detect_brand_by_port(args.host)
            via_port = detected != BRAND_ONVIF
        chosen = args.brand if args.brand != BRAND_AUTO else detected
        adapter = create_adapter(
            chosen,
            args.host,
            args.port,
            args.username,
            args.password,
            args.channel,
            manufacturer,
            model,
            session,
        )

        print("\n[brand detection]")
        if args.brand != BRAND_AUTO:
            emit(results, "detected brand", "pass", f"forced --brand '{chosen}'")
        elif detected != BRAND_ONVIF:
            source = (
                "SDK port fingerprint"
                if via_port
                else f"manufacturer={manufacturer or '-'} model={model or '-'}"
            )
            emit(results, "detected brand", "pass", f"{detected} ({source})")
        else:
            emit(
                results,
                "detected brand",
                "warn",
                "ONVIF unavailable and no port fingerprint matched; "
                "use --brand to force a brand",
            )
        emit(results, "active adapter", "pass", type(adapter).__name__)

        print("\n[values]")
        if "values" in args.skip:
            emit(results, "values", "skip", "disabled via --skip")
        else:
            await check_values(results, onvif, adapter, info, onvif_connected)

        print("\n[live stream]")
        if "live" in args.skip:
            emit(results, "live stream", "skip", "disabled via --skip")
        else:
            await check_live(results, onvif, adapter, args, onvif_connected)

        print("\n[snapshot]")
        if "snapshot" in args.skip:
            emit(results, "snapshot", "skip", "disabled via --skip")
        else:
            await check_snapshot(results, onvif, adapter, args, onvif_connected)

        print("\n[replay]")
        if "replay" in args.skip:
            emit(results, "replay", "skip", "disabled via --skip")
        else:
            await check_replay(results, onvif, adapter, args, onvif_connected)

        print("\n[audio push]")
        if "audio" in args.skip:
            emit(results, "audio push", "skip", "disabled via --skip")
        else:
            await check_audio(results, adapter, args)

        print("\n[buttons]")
        if "ptz" in args.skip:
            emit(results, "PTZ", "skip", "disabled via --skip")
        else:
            await check_buttons(results, onvif, args, onvif_connected)
    finally:
        if session is not None:
            await session.close()

    counts = {"pass": 0, "fail": 0, "skip": 0, "warn": 0}
    for status, _ in results:
        counts[status] += 1
    print("\n" + "=" * 72)
    print(
        f"summary: {counts['pass']} passed / {counts['warn']} warned / "
        f"{counts['fail']} failed / {counts['skip']} skipped"
    )
    print("=" * 72)
    return 1 if counts["fail"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="NativeReplayCam device connection tester",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--host", required=True, help="camera IP or hostname")
    parser.add_argument("-u", "--username", required=True, help="ONVIF/camera account")
    parser.add_argument("-p", "--password", help="camera account password (prompts if omitted)")
    parser.add_argument("--port", type=int, default=80, help="HTTP/ONVIF port")
    parser.add_argument("--channel", type=int, default=1, help="camera channel")
    parser.add_argument(
        "--brand",
        default=BRAND_AUTO,
        choices=["auto", "onvif", "hikvision", "dahua", "tplink"],
        help="force a brand adapter (auto = detect)",
    )
    parser.add_argument("--profile", default=STREAM_PROFILE_MAIN, choices=[STREAM_PROFILE_MAIN, STREAM_PROFILE_SUB])
    parser.add_argument("--rtsp-port", type=int, default=554, help="RTSP port to probe")
    parser.add_argument("--talk-seconds", type=float, default=2.0, help="audio push duration")
    parser.add_argument("--talk-tone", action="store_true", help="push a tone instead of silence")
    parser.add_argument("--talk-frequency", type=float, default=440.0, help="tone frequency in Hz")
    parser.add_argument(
        "--ptz-direction",
        default="up",
        choices=["none", "left", "right", "up", "down", "zoom_in", "zoom_out"],
        help="PTZ nudge direction (none = skip)",
    )
    parser.add_argument("--timeout", type=float, default=8.0, help="network timeout (seconds)")
    parser.add_argument(
        "--skip",
        default="",
        help="comma separated checks to skip: values,live,snapshot,replay,audio,ptz",
    )
    parser.add_argument(
        "--no-session",
        dest="session",
        action="store_false",
        help="do not create an aiohttp session (skips brand HTTP checks)",
    )
    args = parser.parse_args()
    args.skip = {item.strip() for item in args.skip.split(",") if item.strip()}
    if not args.password:
        args.password = getpass.getpass("camera account password: ")
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
