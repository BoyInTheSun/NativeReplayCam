"""Two-way audio (talk) client for TP-Link cameras.

TP-Link cameras have no ONVIF audio backchannel. Instead they speak one of two
vendor protocols for talk-back audio, both carrying G.711 A-law (PCMA):

- ``MULTITRANS`` (newer firmware, port 554) is an RTSP-like handshake followed
  by RTP payload type 8 packets interleaved on channel 1.

- ``streamd`` (older firmware such as the TL-IPC43AN, port 8800) is a Digest
  signed HTTP multipart stream where each 20 ms A-law frame travels as one PES
  packet inside MPEG-TS packets.

The wire bytes mirror those the cameras were tested with (see the
``homebridge-camera-ffmpeg`` talkback implementation), so they are kept
byte-exact rather than "fixed" to match the standards.

This module is self-contained (only asyncio + stdlib) so it can be unit tested
without Home Assistant or aiohttp.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import random
import re
import uuid
from typing import Any

# 20 ms of 8 kHz mono audio = 160 A-law samples.
PCMA_FRAME_SIZE = 160
PCMA_SAMPLE_RATE = 8000

_MULTITRANS_TALK = (
    '{"type":"request","seq":0,"params":{"method":"get","talk":'
    '{"mode":"full_duplex"}}}'
)
_STREAMD_BOUNDARY = "--client-stream-boundary--"
_STREAMD_TALK = (
    '{"params":{"talk":{"mode":"aec"},"method":"get"},"seq":3,"type":"request"}'
)

# MPEG-TS constants for the streamd audio stream.
_TS_PACKET_BYTES = 188
_AUDIO_PID = 0x100
_PMT_PID = 0x1000
_ALAW_STREAM_TYPE = 0x90

# The key and alphabet used by older TP-Link firmware to obscure the password
# that goes into Digest's HA1.
_OBSCURE_KEY = "RDpbLfCPsJZ7fiv"
_OBSCURE_ALPHABET = (
    "yLwVl0zKqws7LgKPRQ84Mdt708T1qQ3Ha7xv3H7NyU84p21BriUWBU43odz3iP4r"
    "BL3cD02KZciXTysVXiV8ngg6vL48rPJyAUw0HurW20xqxv9aYb4M9wK1Ae0wlro5"
    "10qXeU07kV57fQMc8L6aLgMLwygtc0F10aD0g70TOoouyFhdysuRMO51yY5ZlOZZ"
    "LEal1h0t9YQW0Ko7oBwmCAHoic4HYbUyVeU3sfQ1xtXcPcf1aT303wAQhv66qzW"
)


class TplinkTalkError(Exception):
    """Raised when a TP-Link talk session cannot be opened or streamed to."""


# -- Digest auth helpers ---------------------------------------------------


def md5(text: str) -> str:
    """Return the lowercase hex MD5 digest of ``text`` (UTF-8)."""
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def obscured_password(password: str) -> str:
    """The password as older TP-Link firmware takes it for Digest.

    Each character is XORed with the key's (187 past the end of either) and the
    result is picked from the alphabet. The result is as long as the longer of
    the two, so short passwords come out 15 characters long.
    """
    obscured: list[str] = []
    for index in range(max(len(_OBSCURE_KEY), len(password))):
        key = ord(_OBSCURE_KEY[index]) if index < len(_OBSCURE_KEY) else 187
        char = ord(password[index]) if index < len(password) else 187
        obscured.append(_OBSCURE_ALPHABET[(key ^ char) % len(_OBSCURE_ALPHABET)])
    return "".join(obscured)


def parse_challenges(value: str) -> list[dict[str, Any]]:
    """Parse ``WWW-Authenticate`` values into scheme + lowercase params."""
    challenges: list[dict[str, Any]] = []
    for part in re.split(r",\s*(?=(?:basic|digest)\s)", value, flags=re.IGNORECASE):
        trimmed = part.strip()
        match = re.match(r"^([\w-]+)", trimmed)
        if not match:
            continue
        params: dict[str, str] = {}
        for param in re.finditer(
            r'([\w-]+)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^,\s]*))',
            trimmed[match.end() :],
        ):
            name = param.group(1).lower()
            raw = param.group(2) if param.group(2) is not None else param.group(3)
            params[name] = re.sub(r"\\(.)", r"\1", raw)
        challenges.append({"scheme": match.group(1).lower(), "params": params})
    return challenges


def digest_response(
    username: str,
    password: str,
    realm: str,
    nonce: str,
    method: str,
    uri: str,
    qop: dict[str, str] | None = None,
) -> str:
    """The RFC 2617 MD5 digest response hash.

    ``qop``, when given, maps ``nc`` and ``cnonce`` and enables ``qop=auth``.
    """
    ha1 = md5(f"{username}:{realm}:{password}")
    ha2 = md5(f"{method}:{uri}")
    if qop:
        return md5(
            f"{ha1}:{nonce}:{qop['nc']}:{qop['cnonce']}:auth:{ha2}"
        )
    return md5(f"{ha1}:{nonce}:{ha2}")


def _quote(value: str) -> str:
    return f'"{value.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'


def format_digest(fields: list[tuple[str, str, bool]]) -> str:
    """``Digest name="value", ...``; fields with ``bare`` go without quotes."""
    parts: list[str] = []
    for name, value, bare in fields:
        parts.append(f"{name}={value if bare else _quote(value)}")
    return f"Digest {', '.join(parts)}"


# -- MPEG-TS helpers -------------------------------------------------------


def mpeg2_crc32(data: bytes) -> int:
    """CRC-32/MPEG-2: polynomial 0x04C11DB7, init all ones, not reflected."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = (
                ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF
                if crc & 0x80000000
                else (crc << 1) & 0xFFFFFFFF
            )
    return crc


def _section_head(table_id: int, body_len: int) -> bytes:
    return bytes(
        [table_id, (0xB000 | (body_len + 4)) >> 8, (0xB000 | (body_len + 4)) & 0xFF]
    )


def _table_packet(pid: int, section: bytes) -> bytes:
    packet = bytearray(_TS_PACKET_BYTES)
    packet[0] = 0x47
    packet[1] = (0x4000 | pid) >> 8
    packet[2] = (0x4000 | pid) & 0xFF
    packet[3] = 0x10
    packet[4] = 0
    payload = section + mpeg2_crc32(section).to_bytes(4, "big")
    packet[5 : 5 + len(payload)] = payload
    return bytes(packet)


def program_tables() -> bytes:
    """The PAT and PMT packets sent at the start of each streamd connection."""
    pat = bytes(
        [
            0x00,
            0x01,
            0xC1,
            0x00,
            0x00,
            0x00,
            0x01,
            0xE0 | (_PMT_PID >> 8),
            _PMT_PID & 0xFF,
        ]
    )
    pmt = bytes(
        [
            0x00,
            0x01,
            0xC1,
            0x00,
            0x00,
            0xFF,
            0xFF,
            0xF0,
            0x00,
            _ALAW_STREAM_TYPE,
            0xE0 | (_AUDIO_PID >> 8),
            _AUDIO_PID & 0xFF,
            0xF0,
            0x00,
        ]
    )
    return _table_packet(0x0000, _section_head(0x00, len(pat)) + pat) + _table_packet(
        _PMT_PID, _section_head(0x02, len(pmt)) + pmt
    )


class TsMuxer:
    """Puts A-law frames into MPEG-TS packets, counting continuity and PTS."""

    def __init__(self) -> None:
        self._continuity = 0
        self._pts = 0

    def mux(self, frame: bytes, sample_rate: int = PCMA_SAMPLE_RATE) -> bytes:
        """One frame as a PES packet inside 188-byte TS packets."""
        self._pts = (self._pts + int(len(frame) * 90000 / sample_rate)) & 0xFFFFFFFF
        pts = self._pts
        length = 3 + 5 + len(frame)
        head = bytes(
            [
                0x00,
                0x00,
                0x01,
                0xC0,
                length >> 8 if length <= 0xFFFF else 0,
                length & 0xFF if length <= 0xFFFF else 0,
                0x80,
                0x80,
                0x05,
                0x20 | ((pts >> 29) & 0x0E) | 1,
                (pts >> 22) & 0xFF,
                ((pts >> 14) & 0xFF) | 1,
                (pts >> 7) & 0xFF,
                ((pts << 1) & 0xFF) | 1,
            ]
        )
        pes = head + frame
        packets = bytearray()
        first = True
        while pes:
            packet = bytearray(_TS_PACKET_BYTES)
            packet[0] = 0x47
            header_bits = (0x4000 if first else 0) | _AUDIO_PID
            packet[1] = header_bits >> 8
            packet[2] = header_bits & 0xFF
            continuity = self._continuity
            self._continuity = (self._continuity + 1) & 0x0F
            if len(pes) < 184:
                fill = 184 - 1 - len(pes)
                packet[3] = 0x30 | continuity
                packet[4] = fill
                packet[5 + fill : 5 + fill + len(pes)] = pes
                pes = b""
            else:
                packet[3] = 0x10 | continuity
                packet[4 : 4 + 184] = pes[:184]
                pes = pes[184:]
            packets.extend(packet)
            first = False
        return bytes(packets)


# -- RTP helpers -----------------------------------------------------------


class RtpPacketizer:
    """Numbers RTP packets and moves the timestamp by each packet's samples."""

    def __init__(
        self,
        payload_type: int = 8,
        sequence: int = 1,
        timestamp: int = 0,
        ssrc: int | None = None,
    ) -> None:
        self.payload_type = payload_type
        self.sequence = sequence & 0xFFFF
        self.timestamp = timestamp & 0xFFFFFFFF
        self.ssrc = ssrc if ssrc is not None else random.getrandbits(32)

    def packet(self, payload: bytes) -> bytes:
        """One RTP packet: version 2, no padding/extension, no marker bit."""
        packet = bytearray(12 + len(payload))
        packet[0] = 0x80
        packet[1] = self.payload_type & 0x7F
        packet[2] = self.sequence >> 8
        packet[3] = self.sequence & 0xFF
        packet[4:8] = self.timestamp.to_bytes(4, "big")
        packet[8:12] = self.ssrc.to_bytes(4, "big")
        packet[12:] = payload
        self.sequence = (self.sequence + 1) & 0xFFFF
        self.timestamp = (self.timestamp + len(payload)) & 0xFFFFFFFF
        return bytes(packet)


def interleaved(channel: int, packet: bytes) -> bytes:
    """Frame an RTP packet for RTSP over TCP: ``$``, channel, 16-bit length."""
    return bytes([0x24, channel & 0xFF]) + len(packet).to_bytes(2, "big") + packet


# -- G.711 A-law helpers ---------------------------------------------------

# Segment-end decision levels for the A-law encoder (ITU-T G.711).
_ALAW_SEG_END = (0xFF, 0x1FF, 0x3FF, 0x7FF, 0xFFF, 0x1FFF, 0x3FFF, 0x7FFF)


def linear_to_alaw(pcm: int) -> int:
    """G.711 A-law encode one signed 16-bit linear sample (Sun g711.c)."""
    if pcm >= 0:
        mask = 0xD5
    else:
        mask = 0x55
        pcm = -pcm - 8
    seg = 8
    for index in range(8):
        if pcm <= _ALAW_SEG_END[index]:
            seg = index
            break
    if seg >= 8:
        return 0x7F ^ mask
    aval = seg << 4
    if seg < 2:
        aval |= (pcm >> 4) & 0x0F
    else:
        aval |= (pcm >> (seg + 3)) & 0x0F
    return (aval ^ mask) & 0xFF


def pcm16_to_alaw(data: bytes) -> bytes:
    """Convert little-endian signed 16-bit PCM to one A-law byte per sample.

    Odd trailing bytes are ignored (a sample needs two bytes).
    """
    output = bytearray(len(data) // 2)
    for index in range(0, len(data) - 1, 2):
        sample = int.from_bytes(data[index : index + 2], "little", signed=True)
        output[index // 2] = linear_to_alaw(sample)
    return bytes(output)


def alaw_to_frames(data: bytes, frame_size: int = PCMA_FRAME_SIZE) -> list[bytes]:
    """Split A-law audio into ``frame_size`` frames, dropping any short tail."""
    if frame_size <= 0:
        raise ValueError("frame_size must be positive")
    return [
        data[index : index + frame_size]
        for index in range(0, len(data) - frame_size + 1, frame_size)
    ]


# -- Wire helpers ----------------------------------------------------------


def _streamd_post(at: str, authorization: str | None = None) -> bytes:
    lines = ["POST /stream HTTP/1.1", f"Host: {at}"]
    if authorization:
        lines.append(f"Authorization: {authorization}")
    lines.append(f"Content-Type: multipart/mixed; boundary={_STREAMD_BOUNDARY}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin1")


def _streamd_part(
    headers: list[tuple[str, str]], body: bytes, after: bytes = b""
) -> bytes:
    head = [
        f"--{_STREAMD_BOUNDARY}",
        *(f"{name}: {value}" for name, value in headers),
        f"Content-Length: {len(body)}",
        "",
        "",
    ]
    return "\r\n".join(head).encode("latin1") + body + after


def _json_object_end(text: str, start: int) -> int:
    depth = 0
    quoted = False
    index = start
    while index < len(text):
        char = text[index]
        if quoted:
            if char == "\\":
                index += 1
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


_ERROR_CODE_RE = re.compile(r'"error_code"\s*:\s*(-?\d+)')
_SESSION_ID_RE = re.compile(r'"session_id"\s*:\s*"?(\d+)')


def scan_talk_reply(text: str) -> dict[str, Any] | None:
    """The camera's answer to a talk request, or None until it has arrived.

    Returns ``{"error_code": int, "session_id": str | None}``. As the cameras
    were tested, any ``error_code`` of 0 counts as success.
    """
    start = text.find("{")
    while start >= 0:
        end = _json_object_end(text, start)
        if end < 0:
            return None
        object_text = text[start : end + 1]
        codes = _ERROR_CODE_RE.findall(object_text)
        if codes:
            error_code = 0 if "0" in codes else int(codes[0])
            session = _SESSION_ID_RE.search(object_text)
            return {
                "error_code": error_code,
                "session_id": session.group(1) if session else None,
            }
        start = text.find("{", end + 1)
    return None


def _parse_head(data: bytes) -> tuple[int, dict[str, str]]:
    text = data.decode("latin1", "replace")
    lines = text.split("\r\n")
    first = lines[0] if lines else ""
    match = re.match(r"^(?:RTSP|HTTP)/\d\.\d\s+(\d{3})", first)
    status = int(match.group(1)) if match else 0
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            name, _, value = line.partition(":")
            name = name.strip().lower()
            headers.setdefault(name, value.strip())
    return status, headers


def _content_length(headers: dict[str, str]) -> int:
    try:
        return int(headers.get("content-length", "0") or "0")
    except ValueError:
        return 0


def _pick_digest(headers: dict[str, str]) -> dict[str, str] | None:
    value = headers.get("www-authenticate")
    if not value:
        return None
    for challenge in parse_challenges(value):
        if (
            challenge["scheme"] == "digest"
            and challenge["params"].get("nonce") is not None
        ):
            return challenge["params"]
    return None


# -- Async talk client -----------------------------------------------------


class TplinkTalkClient:
    """Streams A-law frames to a TP-Link camera over MULTITRANS or streamd."""

    MULTITRANS_PORT = 554
    STREAMD_PORT = 8800

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        *,
        timeout: float = 5.0,
    ) -> None:
        self.host = host
        self.username = username or ""
        self.password = password or ""
        self.timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._mode: str | None = None
        self._rtp: RtpPacketizer | None = None
        self._muxer: TsMuxer | None = None
        self._session_id = "1"

    @property
    def is_open(self) -> bool:
        """Whether a talk session is currently established."""
        return self._writer is not None and not self._writer.is_closing()

    async def open(self) -> None:
        """Open a talk session, trying MULTITRANS (554) then streamd (8800)."""
        errors: list[str] = []
        try:
            await self._open_multitrans(self.MULTITRANS_PORT)
            return
        except TplinkTalkError as exc:
            errors.append(f"MULTITRANS: {exc}")
            await self._close_socket()
        try:
            await self._open_streamd(self.STREAMD_PORT)
            return
        except TplinkTalkError as exc:
            errors.append(f"streamd: {exc}")
            await self._close_socket()
        raise TplinkTalkError("; ".join(errors))

    async def send_frame(self, frame: bytes) -> None:
        """Stream one 20 ms (160 byte) A-law frame to the camera."""
        if self._writer is None:
            raise TplinkTalkError("talk session is not open")
        if self._mode == "multitrans":
            assert self._rtp is not None
            await self._write_raw(interleaved(1, self._rtp.packet(frame)))
        elif self._mode == "streamd":
            assert self._muxer is not None
            await self._write_raw(
                _streamd_part(
                    [
                        ("Content-Type", "audio/mp2t"),
                        ("X-If-Encrypt", "0"),
                        ("X-Session-Id", self._session_id),
                    ],
                    self._muxer.mux(frame),
                )
            )
        else:
            raise TplinkTalkError("talk session is not open")

    async def close(self) -> None:
        """Close the talk session."""
        self._mode = None
        self._rtp = None
        self._muxer = None
        await self._close_socket()

    # -- MULTITRANS --------------------------------------------------------

    async def _open_multitrans(self, port: int) -> None:
        uri = f"rtsp://{self.host}:{port}/multitrans"
        await self._connect(self.host, port)
        client_uuid = str(uuid.uuid4())

        await self._write_request(
            "MULTITRANS",
            uri,
            [("CSeq", "0"), ("X-Client-UUID", client_uuid)],
        )
        status, headers, _ = await self._read_message()
        if status == 401:
            challenge = _pick_digest(headers)
            if challenge is None:
                raise TplinkTalkError("camera offered no Digest challenge")
            realm = challenge.get("realm", "")
            nonce = challenge.get("nonce", "")
            response = digest_response(
                self.username, self.password, realm, nonce, "MULTITRANS", uri
            )
            authorization = format_digest(
                [
                    ("username", self.username, False),
                    ("realm", realm, False),
                    ("nonce", nonce, False),
                    ("uri", uri, False),
                    ("response", response, False),
                ]
            )
            await self._write_request(
                "MULTITRANS",
                uri,
                [
                    ("CSeq", "1"),
                    ("Authorization", authorization),
                    ("X-Client-UUID", client_uuid),
                ],
            )
            status, headers, _ = await self._read_message()

        if status in (401, 403):
            raise TplinkTalkError("camera refused the user name or password")
        if status != 200:
            raise TplinkTalkError(f"camera does not speak MULTITRANS (status {status})")

        session = headers.get("session", "").split(" ")[0]
        if not session:
            raise TplinkTalkError("camera opened no MULTITRANS session")

        await self._write_request(
            "MULTITRANS",
            uri,
            [
                ("CSeq", "2"),
                ("Session", session),
                ("Content-Type", "application/json"),
            ],
            _MULTITRANS_TALK,
        )
        status, headers, body = await self._read_message()
        reply = scan_talk_reply(body.decode("latin1", "replace"))
        if reply is None:
            reply = await self._read_until_talk_reply()
        if reply["error_code"] != 0:
            raise TplinkTalkError(
                f"camera refused to talk (error {reply['error_code']})"
            )
        self._mode = "multitrans"
        self._rtp = RtpPacketizer(payload_type=8, sequence=1, timestamp=0)

    # -- streamd -----------------------------------------------------------

    async def _open_streamd(self, port: int) -> None:
        at = f"{self.host}:{port}"

        await self._connect(self.host, port)
        await self._write_raw(_streamd_post(at))
        status, headers = await self._read_head()
        challenge = _pick_digest(headers)
        if challenge is None:
            raise TplinkTalkError(
                f"camera at {at} asked for no Digest sign-in (status {status})"
            )
        realm = challenge.get("realm", "")
        nonce = challenge.get("nonce", "")
        opaque = challenge.get("opaque")
        nc = "00000001"
        cnonce = uuid.uuid4().hex
        response = digest_response(
            self.username,
            obscured_password(self.password),
            realm,
            nonce,
            "POST",
            "/stream",
            {"nc": nc, "cnonce": cnonce},
        )
        fields: list[tuple[str, str, bool]] = [
            ("username", self.username, False),
            ("realm", realm, False),
            ("nonce", nonce, False),
            ("uri", "/stream", False),
            ("qop", "auth", True),
            ("nc", nc, True),
            ("cnonce", cnonce, False),
            ("response", response, False),
        ]
        if opaque is not None:
            fields.append(("opaque", opaque, False))
            fields.append(("algorithm", "MD5", True))
        authorization = format_digest(fields)

        await self._close_socket()
        await self._connect(self.host, port)
        await self._write_raw(_streamd_post(at, authorization))
        status, _ = await self._read_head()
        if status in (401, 403):
            raise TplinkTalkError("camera refused the user name or password")
        if status != 200:
            raise TplinkTalkError(f"camera refused the talk stream (status {status})")

        await self._write_raw(
            _streamd_part(
                [("Content-Type", "application/json")],
                _STREAMD_TALK.encode("latin1"),
                after=b"\r\n",
            )
        )
        reply = await self._read_until_talk_reply()
        if reply["error_code"] != 0:
            raise TplinkTalkError(
                f"camera refused to talk (error {reply['error_code']})"
            )
        self._mode = "streamd"
        self._session_id = reply.get("session_id") or "1"
        self._muxer = TsMuxer()
        await self._write_raw(
            _streamd_part(
                [
                    ("Content-Type", "audio/mp2t"),
                    ("X-If-Encrypt", "0"),
                    ("X-Session-Id", self._session_id),
                ],
                program_tables(),
            )
        )

    # -- Socket I/O --------------------------------------------------------

    async def _connect(self, host: str, port: int) -> None:
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=self.timeout
            )
        except (TimeoutError, OSError) as exc:
            raise TplinkTalkError(
                f"cannot connect to {host}:{port}: {exc}"
            ) from exc

    async def _close_socket(self) -> None:
        writer, self._writer = self._writer, None
        self._reader = None
        if writer is not None:
            writer.close()
            with contextlib.suppress(TimeoutError, OSError):
                await writer.wait_closed()

    async def _write_request(
        self, method: str, uri: str, headers: list[tuple[str, str]], body: str | None = None
    ) -> None:
        lines = [f"{method} {uri} RTSP/1.0"]
        lines.extend(f"{name}: {value}" for name, value in headers)
        if body is not None:
            lines.append(f"Content-Length: {len(body.encode('utf-8'))}")
        data = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")
        if body is not None:
            data += body.encode("utf-8")
        await self._write_raw(data)

    async def _write_raw(self, data: bytes) -> None:
        if self._writer is None:
            raise TplinkTalkError("talk session is not open")
        self._writer.write(data)
        try:
            await self._writer.drain()
        except (TimeoutError, OSError) as exc:
            raise TplinkTalkError(f"could not write to camera: {exc}") from exc

    async def _read_head(self) -> tuple[int, dict[str, str]]:
        if self._reader is None:
            raise TplinkTalkError("talk session is not open")
        try:
            data = await asyncio.wait_for(
                self._reader.readuntil(b"\r\n\r\n"), timeout=self.timeout
            )
        except (
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            TimeoutError,
            OSError,
        ) as exc:
            raise TplinkTalkError(f"connection closed while reading: {exc}") from exc
        return _parse_head(data)

    async def _read_message(self) -> tuple[int, dict[str, str], bytes]:
        status, headers = await self._read_head()
        length = _content_length(headers)
        body = await self._read_exact(length) if length else b""
        return status, headers, body

    async def _read_exact(self, length: int) -> bytes:
        if self._reader is None:
            raise TplinkTalkError("talk session is not open")
        try:
            return await asyncio.wait_for(
                self._reader.readexactly(length), timeout=self.timeout
            )
        except (
            asyncio.IncompleteReadError,
            TimeoutError,
            OSError,
        ) as exc:
            raise TplinkTalkError(f"connection closed while reading: {exc}") from exc

    async def _read_until_talk_reply(self) -> dict[str, Any]:
        if self._reader is None:
            raise TplinkTalkError("talk session is not open")
        text = ""
        while True:
            reply = scan_talk_reply(text)
            if reply is not None:
                return reply
            if len(text) > 65536:
                raise TplinkTalkError("talk reply too large")
            try:
                chunk = await asyncio.wait_for(
                    self._reader.read(4096), timeout=self.timeout
                )
            except (TimeoutError, OSError) as exc:
                raise TplinkTalkError(f"connection closed while reading: {exc}") from exc
            if not chunk:
                raise TplinkTalkError("connection closed before the talk reply")
            text += chunk.decode("latin1", "replace")
