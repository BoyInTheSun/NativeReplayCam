"""Tests for the TP-Link two-way audio (talk) protocol helpers.

The expected byte vectors were cross-checked against the reference
implementation (homebridge-camera-ffmpeg ``src/talkback``) via
``dev/verify_tplink_talk.py`` / ``dev/verify_tplink_talk.js``.
"""

from custom_components.nativereplaycam.sdk.tplink_talk import (
    RtpPacketizer,
    TsMuxer,
    alaw_to_frames,
    digest_response,
    format_digest,
    interleaved,
    linear_to_alaw,
    mpeg2_crc32,
    obscured_password,
    parse_challenges,
    pcm16_to_alaw,
    program_tables,
    scan_talk_reply,
)


def test_obscured_password_vectors() -> None:
    assert len(obscured_password("")) == 15  # the length of the key
    assert obscured_password("") == "tyWcQbhc9TefbwK"
    assert obscured_password("admin") == "WaQ7xbhc9TefbwK"
    assert obscured_password("Cam3raPass!") == "QHQi4K4iydwfbwK"


def test_digest_response_rfc2617_qop() -> None:
    # The canonical RFC 2617 example.
    assert digest_response(
        "Mufasa",
        "Circle Of Life",
        "testrealm@host.com",
        "dcd98b7102dd2f0e8b11d0f600bfb0c093",
        "GET",
        "/dir/index.html",
        {"nc": "00000001", "cnonce": "0a4f113b"},
    ) == "6629fae49393a05397450978507c4ef1"


def test_digest_response_without_qop() -> None:
    assert digest_response(
        "Mufasa",
        "Circle Of Life",
        "testrealm@host.com",
        "dcd98b7102dd2f0e8b11d0f600bfb0c093",
        "GET",
        "/dir/index.html",
    ) == "670fd8c2df070c60b045671b8b24ff02"


def test_parse_challenges_digest() -> None:
    challenges = parse_challenges(
        'Digest realm="TP-LINK IPC", nonce="abc123", qop="auth"'
    )
    assert len(challenges) == 1
    assert challenges[0]["scheme"] == "digest"
    assert challenges[0]["params"]["realm"] == "TP-LINK IPC"
    assert challenges[0]["params"]["nonce"] == "abc123"
    assert challenges[0]["params"]["qop"] == "auth"


def test_format_digest_quotes_and_bare_fields() -> None:
    header = format_digest(
        [
            ("username", "admin", False),
            ("uri", "/stream", False),
            ("qop", "auth", True),
            ("nc", "00000001", True),
        ]
    )
    assert header == 'Digest username="admin", uri="/stream", qop=auth, nc=00000001'


def test_mpeg2_crc32_check_value() -> None:
    # CRC-32/MPEG-2 check value for "123456789".
    assert mpeg2_crc32(b"123456789") == 0x0376E6E7


def test_program_tables_are_two_packets() -> None:
    tables = program_tables()
    assert len(tables) == 2 * 188
    # PAT first (PID 0x0000), then PMT (PID 0x1000).
    assert tables[:4] == b"\x47\x40\x00\x10"
    assert tables[188:192] == b"\x47\x50\x00\x10"


def test_ts_muxer_single_frame_per_group() -> None:
    muxer = TsMuxer()
    group = muxer.mux(bytes([0xD5]) * 160)
    assert len(group) == 188
    # PUSI set on the first packet, audio PID 0x100, PTS-only PES (0xC0).
    assert group[:4] == b"\x47\x41\x00\x30"
    # 9 stuffing bytes in the adaptation field push the PES to offset 14.
    assert group[14:18] == b"\x00\x00\x01\xc0"
    # A second frame advances the 90 kHz PTS by 160 samples (1800 each).
    muxer.mux(bytes(160))
    assert muxer._pts == 3600  # noqa: SLF001


def test_rtp_packetizer_and_interleaved_framing() -> None:
    rtp = RtpPacketizer(payload_type=8, sequence=1, timestamp=0, ssrc=0x0BADF00D)
    packet = rtp.packet(bytes([0xD5]) * 160)
    # Version 2, payload type 8, sequence 1, timestamp 0.
    assert packet[:4] == b"\x80\x08\x00\x01"
    assert packet[8:12] == b"\x0b\xad\xf0\x0d"
    assert rtp.sequence == 2
    assert rtp.timestamp == 160

    framed = interleaved(1, packet)
    assert framed[:4] == b"\x24\x01\x00\xac"  # 0xAC == 172 == 12 + 160
    assert framed[4:] == packet


def test_scan_talk_reply_finds_error_code() -> None:
    reply = scan_talk_reply('{"error_code": 0, "session_id": "42"}')
    assert reply == {"error_code": 0, "session_id": "42"}

    # A JSON object without error_code is ignored; the next one wins.
    reply = scan_talk_reply(
        '{"type":"response","seq":0} {"error_code": 1, "session_id": "7"}'
    )
    assert reply == {"error_code": 1, "session_id": "7"}

    # Incomplete object returns None until the whole object has arrived.
    assert scan_talk_reply('{"error_code": ') is None


def test_linear_to_alaw_vectors() -> None:
    assert linear_to_alaw(0) == 0xD5  # silence
    assert linear_to_alaw(100) == 0xD3
    assert linear_to_alaw(-100) == 0x50
    assert linear_to_alaw(3000) == 0x92
    assert linear_to_alaw(-3000) == 0x12
    assert linear_to_alaw(32767) == 0xAA
    assert linear_to_alaw(-32768) == 0x2A


def test_pcm16_to_alaw_little_endian() -> None:
    # Signed 16-bit little-endian samples 0, +100, -100.
    assert pcm16_to_alaw(b"\x00\x00\x64\x00\x9c\xff") == b"\xd5\xd3\x50"
    assert pcm16_to_alaw(b"") == b""
    # Odd trailing byte is ignored (needs a full sample).
    assert pcm16_to_alaw(b"\x00") == b""


def test_alaw_to_frames_drops_short_tail() -> None:
    data = bytes(i % 256 for i in range(400))  # 2 full 160-byte frames + 80 tail
    frames = alaw_to_frames(data, frame_size=160)
    assert len(frames) == 2
    assert frames[0] == data[:160]
    assert frames[1] == data[160:320]

    assert alaw_to_frames(data, frame_size=400) == [data[:400]]
    assert alaw_to_frames(data, frame_size=401) == []
