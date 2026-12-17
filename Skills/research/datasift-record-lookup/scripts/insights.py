"""What the message board says about this seller. Diggs' lookup only."""

_MOTIVATION_HIGH = [
    "need to sell", "needs to sell", "motivated", "behind on", "foreclosure",
    "divorce", "inherited", "can't afford", "cant afford", "vacant", "tired landlord",
    "estate", "probate", "ready to sell", "willing to hear", "make me an offer",
]
_MOTIVATION_LOW = [
    "not interested", "don't want to sell", "dont want to sell", "not selling",
    "happy here", "no thanks", "already sold", "off market",
]

_ROOF_GOOD = ["new roof", "roof replaced", "replaced the roof", "brand new roof"]
_ROOF_BAD = ["needs roof", "bad roof", "roof leak", "roof leaking", "needs a new roof", "roof is shot"]
_HVAC_GOOD = ["new ac", "new hvac", "new unit", "new air conditioner", "ac is new", "hvac replaced"]
_HVAC_BAD = ["no ac", "ac broken", "hvac broken", "needs ac", "needs hvac", "ac doesn't work", "ac doesnt work"]
_WH_GOOD = ["new water heater", "water heater replaced"]
_WH_BAD = ["water heater broken", "no hot water"]
_PLUMBING_BAD = ["plumbing issues", "pipes leak", "pipe leak", "needs plumbing", "plumbing problems"]
_ELECTRICAL_BAD = ["electrical issues", "wiring issues", "needs electrical", "outdated electrical", "knob and tube"]


def extract_insights_from_messages(messages: list[dict]) -> dict:
    """Scan call notes for motivation, condition, callback, listing, and title signals."""
    text = " ".join((m.get("message") or "").lower() for m in messages)

    hi_hits = [p for p in _MOTIVATION_HIGH if p in text]
    lo_hits = [p for p in _MOTIVATION_LOW if p in text]
    if lo_hits and not hi_hits:
        motivation = "low"
    elif hi_hits and not lo_hits:
        motivation = "high"
    elif hi_hits and lo_hits:
        motivation = "medium"
    else:
        motivation = "unknown"

    def scan(good_list: list[str], bad_list: list[str]) -> dict:
        bad = [b for b in bad_list if b in text]
        if bad:
            return {"condition": "needs_replacement", "notes": f"Call notes flagged: {bad}"}
        good = [g for g in good_list if g in text]
        if good:
            return {"condition": "good", "notes": f"Call notes indicated: {good}"}
        return {"condition": "unknown", "notes": ""}

    callback = None
    for window in ("noon", "morning", "evening", "afternoon"):
        if window in text:
            callback = window
            break

    listing_mentioned = any(s in text for s in [
        "has a contract", "already listed", "on market", "with a realtor", "with an agent",
        "listed it", "agent's got it",
    ])

    title_flags = [
        flag for flag in [
            "probate", "estate", "divorce", "bankruptcy", "deceased", "lis pendens",
            "foreclosure", "tax sale", "attorney", "lawyer",
        ]
        if flag in text
    ]

    return {
        "motivation_level": motivation,
        "motivation_hits": hi_hits + lo_hits,
        "capex_hints": {
            "roof": scan(_ROOF_GOOD, _ROOF_BAD),
            "hvac": scan(_HVAC_GOOD, _HVAC_BAD),
            "water_heater": scan(_WH_GOOD, _WH_BAD),
            "plumbing": scan([], _PLUMBING_BAD),
            "electrical": scan([], _ELECTRICAL_BAD),
        },
        "callback_window": callback,
        "listing_mentioned": listing_mentioned,
        "title_flags": title_flags,
    }
