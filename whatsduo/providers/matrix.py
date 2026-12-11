"""Minimal prototype for a second provider using an official Matrix API.

Only two Client-Server API endpoints are used:

* ``GET /_matrix/client/v3/account/whoami`` — verify the bearer token and
  return the authenticated user id;
* ``GET /_matrix/client/v3/joined_rooms`` — list *room IDs only*.

No message text, chat content, private keys or cookies are read, no events are
sent, and no unofficial API or DOM integration is used. The provider declares
no message-content capability; a full Matrix client remains out of scope.
"""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

MAX_RESPONSE_BYTES = 1_048_576
TIMEOUT_SECONDS = 10


class MatrixAPIError(RuntimeError):
    """Sanitised API error; never embeds the bearer token or response body."""


@dataclass(frozen=True)
class MatrixIdentity:
    homeserver: str
    user_id: str
    device_id: str = ""


@dataclass(frozen=True)
class MatrixConnection:
    identity: MatrixIdentity
    joined_room_ids: tuple[str, ...]
    capabilities: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "homeserver": self.identity.homeserver,
            "user_id": self.identity.user_id,
            "device_id": self.identity.device_id,
            "joined_room_count": len(self.joined_room_ids),
            "joined_room_ids": list(self.joined_room_ids[:20]),
            "capabilities": dict(self.capabilities),
        }


def normalise_homeserver(homeserver: str) -> str:
    """Accept only a bare HTTPS origin; userinfo, paths and queries are refused."""
    if not isinstance(homeserver, str):
        raise ValueError("Homeserver must be a string")
    value = homeserver.strip()
    if not value:
        raise ValueError("Homeserver URL is required")
    if "://" not in value:
        value = "https://" + value
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme != "https":
        raise ValueError("Homeserver must use HTTPS")
    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Homeserver must be a bare HTTPS origin")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("Homeserver must be a bare HTTPS origin")
    port = parsed.port if parsed.port is not None else 443
    try:
        hostname = parsed.hostname.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("Invalid homeserver hostname") from exc
    host = f"[{hostname}]" if ":" in hostname else hostname
    origin = f"https://{host}"
    if port != 443:
        origin += f":{port}"
    return origin


def _request(
    origin: str,
    path: str,
    token: str,
    *,
    opener: Any = None,
) -> dict[str, Any]:
    if not token or "\x00" in token or any(ch.isspace() for ch in token):
        raise ValueError("A valid access token is required")
    url = origin + path
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        method="GET",
    )
    # This prototype intentionally uses the system proxy environment and the
    # default certificate store; do not send the token to an arbitrary URL.
    context = ssl.create_default_context()
    try:
        if opener is not None:
            response = opener.open(request, timeout=TIMEOUT_SECONDS)
        else:
            response = urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=context)
        with response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        # Matrix may return a JSON errcode; do not expose the response body.
        raise MatrixAPIError(f"Matrix API returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MatrixAPIError("Matrix API request failed") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise MatrixAPIError("Matrix API response is too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MatrixAPIError("Matrix API returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise MatrixAPIError("Matrix API returned an unexpected response")
    return payload


def verify_connection(
    homeserver: str,
    token: str,
    *,
    opener: Any = None,
) -> MatrixConnection:
    """Verify a token and return bounded room metadata, never message content."""
    origin = normalise_homeserver(homeserver)
    identity_data = _request(origin, "/_matrix/client/v3/account/whoami", token, opener=opener)
    user_id = identity_data.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise MatrixAPIError("Matrix API did not return a user id")
    device_id = identity_data.get("device_id")
    if not isinstance(device_id, str):
        device_id = ""
    rooms_data = _request(origin, "/_matrix/client/v3/joined_rooms", token, opener=opener)
    raw_rooms = rooms_data.get("joined_rooms")
    if not isinstance(raw_rooms, list):
        raise MatrixAPIError("Matrix API did not return a joined-room list")
    room_ids: list[str] = []
    for room_id in raw_rooms:
        if not isinstance(room_id, str) or not room_id or "\x00" in room_id:
            continue
        if room_id.startswith("!") and len(room_id) <= 255:
            room_ids.append(room_id)
        if len(room_ids) >= 500:
            break
    from ..core.capabilities import MATRIX

    return MatrixConnection(
        identity=MatrixIdentity(origin, user_id, device_id),
        joined_room_ids=tuple(room_ids),
        capabilities=MATRIX.capabilities.__dict__.copy(),
    )
