"""Shared transport only. No model tools, CRM writes, logging of payloads or implicit retries."""
from __future__ import annotations

import os

import httpx


class ProviderError(RuntimeError):
    def __init__(self, message, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def credential(name):
    value = os.environ.get(name, "").strip()
    if not value or not value.isascii() or not value.isprintable():
        raise ProviderError(f"Configure {name} in private settings.")
    return value


def request(transport, method, url, *, headers, body=None, params=None, expected=200):
    """One attempt. Never follow a redirect with a credential or expose a provider error body."""
    try:
        # Use the transport directly. Client INFO logs would include a phone in Trestle's URL.
        req = httpx.Request(method, url, headers=headers, json=body, params=params,
                            extensions={"timeout": httpx.Timeout(30).as_dict()})
        if transport is None:
            with httpx.HTTPTransport(retries=0) as connection:
                response = connection.handle_request(req)
                response.read()
        else:
            response = transport.handle_request(req)
            response.read()
    except (httpx.HTTPError, OSError, ValueError):
        raise ProviderError("Transport failure. Reconcile the original request before retrying.") from None
    try:
        if response.status_code != expected:
            delay = response.headers.get("Retry-After", "")
            wait = int(delay) if delay.isdigit() and len(delay) <= 8 else None
            raise ProviderError(f"Provider HTTP {response.status_code}. Check the original request.",
                                response.status_code, wait)
        try:
            data = response.json()
        except ValueError:
            raise ProviderError("Invalid provider response. Check the original request.") from None
        if not isinstance(data, dict):
            raise ProviderError("Expected a JSON object.")
        return data
    finally:
        response.close()


def fields(row, required, optional=()):
    """Send only this provider's input fields. Never forward a whole CRM row."""
    if not isinstance(row, dict):
        raise ValueError("Expected one input record.")
    result = {}
    for key in (*required, *optional):
        value = row.get(key)
        if value is None and key in optional:
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing or invalid {key}.")
        result[key] = value.strip()
    return result
