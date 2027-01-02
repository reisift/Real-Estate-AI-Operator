"""DirectSkip api0v2. One chargeable request. An uncertain outcome requires manual reconciliation."""
from skip_provider import ProviderError, credential, fields, request

URL = "https://api0.directskip.com/v2/search_contact.php"
REQUIRED = ("first_name", "last_name", "mailing_address", "mailing_city", "mailing_state", "mailing_zip",
            "property_address", "property_city", "property_state", "property_zip", "client_reference")


def prepare(row):
    data = fields(row, REQUIRED)
    data["custom_field_1"] = data.pop("client_reference")
    return data


def search(row, *, transport=None):
    body = prepare(row)
    body["api_key"] = credential("DIRECTSKIP_API_KEY")
    data = request(transport, "POST", URL, headers={"Accept": "application/json"}, body=body)
    status = data.get("status")
    if not isinstance(status, dict) or status.get("error") != "":
        raise ProviderError("DirectSkip did not confirm success. Check API access, allowed IP and billing.")
    if not isinstance(data.get("contacts"), list):
        raise ProviderError("Missing DirectSkip contacts. Check the original search.")
    return data
