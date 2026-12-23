"""Live debugging tool: stream two-way (talk) audio to a TP-Link camera.

Talks through the same vendor protocols as the integration
(``MULTITRANS`` on port 554 / ``streamd`` on port 8800), so it can be used to
validate the implementation against real hardware without Home Assistant.

Examples::

    python dev/tplink_talk_probe.py --host 192.168.1.20 -u admin -p pass --dry-run
    python dev/tplink_talk_probe.py --host 192.168.1.20 -u admin -p pass --duration 5
    python dev/tplink_talk_probe.py --host 192.168.1.20 -u admin -p pass --port 8800

The audio sent is a sine tone (440 Hz by default); ``--silence`` sends silence.
``--dry-run`` only performs the local A-law / RTP / MPEG-TS packing and reports
byte counts, never touching the network.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import math
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_talk_path = (
    REPO_ROOT
    / "custom_components"
    / "nativereplaycam"
    / "sdk"
    / "tplink_talk.py"
)
_spec = importlib.util.spec_from_file_location("nativereplaycam_tplink_talk", _talk_path)
_tt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_tt)

PCMA_FRAME_SIZE = _tt.PCMA_FRAME_SIZE
PCMA_SAMPLE_RATE = _tt.PCMA_SAMPLE_RATE
RtpPacketizer = _tt.RtpPacketizer
TplinkTalkClient = _tt.TplinkTalkClient
TsMuxer = _tt.TsMuxer
interleaved = _tt.interleaved
linear_to_alaw = _tt.linear_to_alaw


def tone_frames(duration: float, frequency: float) -> list[bytes]:
    """Generate ``duration`` seconds of an 8 kHz A-law sine tone, 20 ms frames."""
    frames: list[bytes] = []
    total_samples = int(PCMA_SAMPLE_RATE * duration)
    for offset in range(0, total_samples, PCMA_FRAME_SIZE):
        frame = bytearray(PCMA_FRAME_SIZE)
        for index in range(PCMA_FRAME_SIZE):
            sample = offset + index
            value = int(
                0x6000
                * math.sin(2 * math.pi * frequency * sample / PCMA_SAMPLE_RATE)
            )
            frame[index] = linear_to_alaw(value)
        frames.append(bytes(frame))
    return frames


def silence_frames(duration: float) -> list[bytes]:
    """Generate ``duration`` seconds of A-law silence (0xD5), 20 ms frames."""
    count = int(PCMA_SAMPLE_RATE * duration / PCMA_FRAME_SIZE)
    return [bytes([0xD5]) * PCMA_FRAME_SIZE for _ in range(count)]


def report_packing(frames: list[bytes]) -> None:
    """Print the byte sizes the local packing would produce (no network)."""
    rtp = RtpPacketizer(payload_type=8, sequence=1, timestamp=0, ssrc=0x0BADF00D)
    rtp_bytes = sum(len(interleaved(1, rtp.packet(frame))) for frame in frames)
    muxer = TsMuxer()
    ts_bytes = sum(len(muxer.mux(frame)) for frame in frames)
    print(f"frames: {len(frames)} ({len(frames) * PCMA_FRAME_SIZE} A-law bytes)")
    print(f"MULTITRANS interleaved bytes: {rtp_bytes}")
    print(f"streamd MPEG-TS bytes: {ts_bytes}")


async def run(args: argparse.Namespace) -> int:
    frames = silence_frames(args.duration) if args.silence else tone_frames(
        args.duration, args.frequency
    )
    report_packing(frames)

    if args.dry_run:
        print("dry-run: no network connection opened")
        return 0

    client = TplinkTalkClient(args.host, args.username, args.password)
    try:
        if args.port is not None:
            if args.port == TplinkTalkClient.MULTITRANS_PORT:
                await client._open_multitrans(args.port)  # noqa: SLF001
            else:
                await client._open_streamd(args.port)  # noqa: SLF001
        else:
            await client.open()
        print(f"talk session open (mode={client._mode})")  # noqa: SLF001
        for frame in frames:
            await client.send_frame(frame)
            await asyncio.sleep(PCMA_FRAME_SIZE / PCMA_SAMPLE_RATE)
        print(f"streamed {len(frames)} frames")
        return 0
    finally:
        await client.close()
        print("talk session closed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("-u", "--username", required=True)
    parser.add_argument("-p", "--password", required=True)
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="force protocol port (554 MULTITRANS / 8800 streamd); "
        "default: auto-detect",
    )
    parser.add_argument("--duration", type=float, default=5.0)
    parser.add_argument("--frequency", type=float, default=440.0)
    parser.add_argument("--silence", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
