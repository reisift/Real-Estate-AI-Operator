"""TrestleIQ phone intelligence. No optional add-ons."""
import re

from skip_provider import ProviderError, credential, request


def normalize(phone):
    if not isinstance(phone, str) or not re.fullmatch(r"\+?[\d ()\-.]+", phone):
        raise ValueError("Expected a US phone number.")
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if not re.fullmatch(r"[2-9][0-9]{2}[2-9][0-9]{6}", digits):
        raise ValueError("Invalid US phone number.")
    return digits


def score(phone, *, transport=None):
    result = request(transport, "GET", "https://api.trestleiq.com/3.0/phone_intel",
                     headers={"x-api-key": credential("TRESTLE_API_KEY"), "Accept": "application/json"},
                     params={"phone": normalize(phone)})
    if result.get("error") or result.get("is_valid") is False:
        raise ProviderError("Trestle did not verify this phone. Do not mark it scored.")
    return result


def tier(score):
    if type(score) is not int or not 0 <= score <= 100:
        return "Unscored"
    for floor, label in ((81, "Dial First"), (61, "Dial Second"), (41, "Dial Third"), (21, "Dial Fourth")):
        if score >= floor:
            return label
    return "Drop"


def record_type(value):
    """Keep the provider type separately. DataSift has fewer categories."""
    return {"MOBILE": "MOBILE", "LANDLINE": "LANDLINE", "FIXEDVOIP": "LANDLINE",
            "NONFIXEDVOIP": "LANDLINE", "TOLLFREE": "LANDLINE"}.get(value)
