"""Phone numbers never reach a model or the chat in full, only their last four digits.

Every tool result passes through mask_phones() before the model sees it (app/skills.py run_tool),
and so does any text a tool posts under the agent's reply. The whole number stays in DataSift,
where the operator dials from.

  phone fields   primary_phone, phone, mobile, *_phone, and "number" inside a phones list
  text           numbers written the way people write them in notes: (865) 555-0100,
                 865-555-0100, 865.555.0100, +1 865 555 0100, and bare runs shaped like a US
                 number (8655550100, 18655550100, +18655550100; area code and exchange start 2-9)
Numbers stored as JSON numbers outside phone fields are left alone, so record ids and amounts survive.
"""
from __future__ import annotations

import re
from typing import Any

_PHONE_KEYS = {"phone", "phone_number", "primary_phone", "mobile", "cell", "landline"}

_WRITTEN = re.compile(
    r"(?<!\w)(?:\+?1[ .-]?)?(?:\(\d{3}\) ?|\d{3}[ .-])\d{3}[ .-]\d{4}(?!\w)"  # 865-555-0100, (865) 555-0100
    r"|(?<![\w+])\+?1?[2-9]\d{2}[2-9]\d{6}(?!\w)"  # 8655550100, +18655550100
)
_EMAIL = re.compile(
    r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9-]+(?:\.[A-Z0-9-]+)*\.[A-Z]{2,}(?![\w-])",
    re.I,
)


def mask_number(value: Any) -> Any:
    """A phone number as it may be shown: "ending 0100". Short or empty values pass through."""
    if value is None or isinstance(value, bool):
        return value
    digits = re.sub(r"\D", "", str(value))
    if len(digits) < 7:
        return value
    return f"ending {digits[-4:]}"


def _is_phone_key(key: str) -> bool:
    k = key.lower()
    return k in _PHONE_KEYS or k.endswith("_phone") or k.endswith("_phone_number")


def mask_text(text: str) -> str:
    return _WRITTEN.sub(lambda m: mask_number(m.group(0)), text)


def has_phone(text: str) -> bool:
    return bool(_WRITTEN.search(text or ""))


def has_email(text: str) -> bool:
    return bool(_EMAIL.search(text or ""))


def has_contact(text: str) -> bool:
    """True when text contains a phone number or email address."""
    return has_phone(text) or has_email(text)


def mask_phones(value: Any, _in_phones: bool = False) -> Any:
    """A copy of `value` (dict, list, str, anything JSON-like) with every phone number masked."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            name = str(key)
            scalar = isinstance(item, (str, int)) and not isinstance(item, bool)
            if name == "content_b64":
                out[key] = item  # binary file bytes, not text
            elif scalar and (_is_phone_key(name) or (_in_phones and name.lower() == "number")):
                out[key] = mask_number(item)
            else:
                out[key] = mask_phones(item, _in_phones or "phone" in name.lower())
        return out
    if isinstance(value, list):
        return [mask_phones(item, _in_phones) for item in value]
    if isinstance(value, str):
        return mask_text(value)
    return value
