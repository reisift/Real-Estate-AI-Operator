"""
datasift_auth.py — DataSift Open API auth for every agent.

Reads the team-wide key from the environment (Fly secret or local .env):
  DATASIFT_API_KEY   (REISIFT_API_KEY accepted as a legacy alias)

Always confirm auth details at https://developers.datasift.ai/ — the portal wins.
"""

from __future__ import annotations

import os
from typing import Optional

BASE_URLS = {
    "api": "https://apiv2.reisift.io",
    "map": "https://map.reisift.io",
}

_ENV_API_KEY_NAMES = ("DATASIFT_API_KEY", "REISIFT_API_KEY")


class DataSiftAuthError(RuntimeError):
    """Missing API key, or the server rejected it (401)."""


def get_api_key() -> str:
    for name in _ENV_API_KEY_NAMES:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    raise DataSiftAuthError(
        "DATASIFT_API_KEY is not set. Add it to .env (local) or Fly secrets."
    )


def get_headers(
    *,
    content_type: Optional[str] = "application/json",
    method_override: Optional[str] = None,
) -> dict:
    headers = {
        "authorization": "Api-Key " + get_api_key(),
        "accept": "application/json, text/plain, */*",
    }
    if content_type:
        headers["content-type"] = content_type
    if method_override:
        headers["x-http-method-override"] = method_override
    return headers
