"""Cross-check the Python TP-Link talk port against the TypeScript reference.

Usage: python dev/verify_tplink_talk.py

Its JSON output must match ``node dev/verify_tplink_talk.js`` exactly. Only
deterministic inputs are used (fixed SSRC, zero/silence frames).
"""

from __future__ import annotations

import importlib.util
import json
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

RtpPacketizer = _tt.RtpPacketizer
TsMuxer = _tt.TsMuxer
digest_response = _tt.digest_response
interleaved = _tt.interleaved
obscured_password = _tt.obscured_password
program_tables = _tt.program_tables

out: dict[str, object] = {}
out["alphabetLen"] = len(_tt._OBSCURE_ALPHABET)  # noqa: SLF001
out["obscured_empty"] = obscured_password("")
out["obscured_pass"] = obscured_password("admin")
out["obscured_cam"] = obscured_password("Cam3raPass!")
out["obscured_long"] = obscured_password("a-longer-password-here")

out["digest_rfc2617"] = digest_response(
    "Mufasa",
    "Circle Of Life",
    "testrealm@host.com",
    "dcd98b7102dd2f0e8b11d0f600bfb0c093",
    "GET",
    "/dir/index.html",
)
out["digest_rfc2617_qop"] = digest_response(
    "Mufasa",
    "Circle Of Life",
    "testrealm@host.com",
    "dcd98b7102dd2f0e8b11d0f600bfb0c093",
    "GET",
    "/dir/index.html",
    {"nc": "00000001", "cnonce": "0a4f113b"},
)
out["digest_multitrans"] = digest_response(
    "admin", "pass", "TP-LINK IPC", "abc123", "MULTITRANS",
    "rtsp://192.168.1.20:554/multitrans",
)
out["digest_streamd"] = digest_response(
    "admin",
    obscured_password("pass"),
    "TP-LINK IPC",
    "abc123",
    "POST",
    "/stream",
    {"nc": "00000001", "cnonce": "deadbeef"},
)

tables = program_tables()
out["programTablesLen"] = len(tables)
out["programTablesHex"] = tables.hex()

muxer = TsMuxer()
group1 = muxer.mux(bytes([0xD5]) * 160)
group2 = muxer.mux(bytes(160))
out["tsGroup1Len"] = len(group1)
out["tsGroup1Hex"] = group1.hex()
out["tsGroup2Len"] = len(group2)
out["tsGroup2Hex"] = group2.hex()
out["tsPtsAfterTwo"] = muxer._pts  # noqa: SLF001

rtp = RtpPacketizer(payload_type=8, sequence=1, timestamp=0, ssrc=0x0BADF00D)
rtp_pkt = rtp.packet(bytes([0xD5]) * 160)
out["rtpHex"] = rtp_pkt.hex()
out["interleavedHex"] = interleaved(1, rtp_pkt).hex()

print(json.dumps(out, indent=2, sort_keys=True))
