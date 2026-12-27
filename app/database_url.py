"""Is DATABASE_URL shaped like a Postgres address?

scripts/verify_setup.py asks before a deploy and app/bus.py asks before connecting, so both give the
same answer. Standard library only, no network, and it never repeats any part of the value.

The address form is postgresql://user:password@host:port/name. The app also takes Postgres's keyword form
(host=... user=...), which only the driver can read. Both end in settings_problem().
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import unquote

_ENCODE = "If the password has a symbol like @ / or %, write it as %40, %2F or %25"
_COPY = "Copy it again from Supabase → Connect"
KEYWORDS = re.compile(r"[a-z_]+\s*=")  # how the keyword form starts. An address starts with its scheme.
# In Postgres, but not for the team: service reads a file the cloud doesn't have, and a replication
# connection can't run the team's queries.
EXCLUDED = frozenset(("service", "replication"))
# Everything else Postgres accepts (libpq 18).
OPTIONS = frozenset("""
    user password dbname host hostaddr port passfile connect_timeout options application_name
    fallback_application_name client_encoding target_session_attrs load_balance_hosts channel_binding require_auth
    requirepeer keepalives keepalives_idle keepalives_interval keepalives_count tcp_user_timeout
    sslmode sslnegotiation sslcompression sslcert sslkey sslkeylogfile sslpassword sslcertmode sslrootcert sslcrl sslcrldir
    sslsni ssl_min_protocol_version ssl_max_protocol_version min_protocol_version max_protocol_version
    gssencmode gssdelegation gsslib krbsrvname scram_client_key scram_server_key
    oauth_issuer oauth_client_id oauth_client_secret oauth_scope
""".split())
_SSLMODES = ("disable", "allow", "prefer", "require", "verify-ca", "verify-full")


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def _is_host(text: str) -> bool:
    """A name, an IP address, or the folder of a local socket."""
    return text.startswith("/") or bool(re.fullmatch(r"[A-Za-z0-9._-]+", text)) or _is_ip(text)


def settings_problem(settings: dict[str, str]) -> str:
    """"" when the team can use these parsed settings, from either form, else words that follow "DATABASE_URL"."""
    if EXCLUDED & settings.keys():
        return "uses the service or replication option, which the team can't use. Take it out"
    if settings.get("sslmode", "require") not in _SSLMODES:
        return "has an sslmode that isn't one Postgres knows. Use sslmode=require"
    hosts = settings["host"].split(",") if settings.get("host") else []
    numbers = settings["hostaddr"].split(",") if settings.get("hostaddr") else []
    ports = (settings.get("port") or "").split(",")
    if (not all(map(_is_host, hosts)) or not all(map(_is_ip, numbers))
            or not all(p == "" or re.fullmatch(r"[0-9]{1,5}", p) and 1 <= int(p) <= 65535 for p in ports)):
        return f"has a server address or port that isn't valid. {_ENCODE}"
    if (hosts and numbers and len(hosts) != len(numbers)) or len(ports) not in (1, len(numbers or hosts)):
        return f"lists a different number of servers and ports. {_COPY}"
    return ""


def problem(url: str) -> str:
    """"" when the address form is well formed, else words that follow "DATABASE_URL"."""
    url = url.strip()
    if not url:
        return "is empty"
    if "[YOUR-PASSWORD]" in url.upper() or re.search(r":\[[^\]@]*\]@", url):
        return "still has [YOUR-PASSWORD], or its square brackets. Put only the password there"
    if KEYWORDS.match(url):
        return f"is in the host=... form, which this check can't read. Use the postgresql:// form. {_COPY}"
    start = re.match(r"postgres(?:ql)?://", url)
    if not start:
        return "doesn't start with postgresql://. Copy it again from Supabase → Connect"
    if re.search(r"[\s\x00-\x1f\x7f]", url):
        return "has a space or line break in it. Copy it again from Supabase → Connect"
    if re.search(r"%(?![0-9A-Fa-f]{2})|%00", url):
        return f"has a % that isn't followed by a valid code. {_ENCODE}"
    # Postgres reads the user and password up to the first @, unless a / comes before it.
    rest = url[start.end():]
    after = rest.partition("@")[2] if "@" in rest.split("/")[0] else rest
    if "@" in after.split("?")[0]:
        return f"has a symbol in the password that splits the address. {_ENCODE}"
    servers, _, query = re.fullmatch(r"([^/?]*)(/[^?]*)?(?:\?(.*))?", after).groups()

    hosts, ports = [], []
    for server in servers.split(","):
        found = re.fullmatch(r"(?:\[([^\[\]]+)\]|([^:\[\]]*))(?::(.*))?", server)
        if not found or (found[1] and not _is_ip(unquote(found[1]))):
            return f"has a server address or port that isn't valid. {_ENCODE}"
        hosts.append(unquote(found[1] or found[2]))
        ports.append(unquote(found[3] or ""))
    # As Postgres reads them: the last one wins, and it replaces what came before the ?.
    settings = {"host": ",".join(hosts), "port": ",".join(ports)}
    for pair in (query or "").removesuffix("&").split("&") if query else ():
        if pair.count("=") != 1:
            return f"has something after the ? that isn't written as name=value. {_COPY}"
        name, value = map(unquote, pair.split("="))
        if (name, value) == ("ssl", "true"):
            name, value = "sslmode", "require"
        if name not in OPTIONS | EXCLUDED:
            return f"has an option after the ? that the team can't use. Check its spelling, like sslmode=require. {_COPY}"
        settings[name] = value

    if not settings["host"] and not settings.get("hostaddr"):
        return f"has no server address in it. {_COPY}"
    return settings_problem(settings)
