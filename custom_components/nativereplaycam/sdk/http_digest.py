"""Shared HTTP Digest authentication helpers (RFC 2617, MD5).

Used by brand adapters whose HTTP APIs require Digest instead of Basic auth
(Hikvision ISAPI) and by the TP-Link streamd talk protocol. Kept dependency
free (stdlib only) so it can be unit tested without Home Assistant.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any


def md5(text: str) -> str:
    """Return the lowercase hex MD5 digest of ``text`` (UTF-8)."""
    return hashlib.md5(text.encode("utf-8")).hexdigest()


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
        return md5(f"{ha1}:{nonce}:{qop['nc']}:{qop['cnonce']}:auth:{ha2}")
    return md5(f"{ha1}:{nonce}:{ha2}")


def _quote(value: str) -> str:
    return f'"{value.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'


def format_digest(fields: list[tuple[str, str, bool]]) -> str:
    """``Digest name="value", ...``; fields with ``bare`` go without quotes."""
    parts: list[str] = []
    for name, value, bare in fields:
        parts.append(f"{name}={value if bare else _quote(value)}")
    return f"Digest {', '.join(parts)}"
