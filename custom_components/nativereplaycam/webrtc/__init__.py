"""WebRTC helpers backed by a go2rtc instance."""

from .go2rtc import Go2RtcClient, Go2RtcError

__all__ = ["Go2RtcClient", "Go2RtcError"]
