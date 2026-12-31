"""Paid usage policy for one task: free reads, an explicitly authorized amount, or a refusal.

The policy comes from the operator's own words in the turn, or from the parent task that
delegated the work. It is enforced in the DataSift client as a ceiling around the whole task,
so a skill whose arguments are missing or contradictory still cannot open paid detail.
"""
from __future__ import annotations

import contextlib
import re
import sys
from contextvars import ContextVar
from pathlib import Path

_CLIENTS = str(Path(__file__).resolve().parents[1] / "clients")
if _CLIENTS not in sys.path:
    sys.path.insert(0, _CLIENTS)

from datasift_account import Account  # noqa: E402
from throttle import account_id  # noqa: E402

# Paying us for this work. A billing or fee clause is about us unless it names a deal-side bill.
# Target nouns are not listed. Unclear billing talk is not a yes to spend.
_BILLING = re.compile(r"\b(?:bill(?:s|ed|ing)?|invoic(?:e|es|ed|ing)|fees?|billable)\b", re.I)
_DEAL_BILL = re.compile(
    r"\b(?:sellers?|buyers?|(?:home)?owners?|tenants?|heirs?|executors?|"
    r"utility|utilities|electric(?:ity)?|water|gas|sewer|hoa|tax(?:es)?|mortgage|insurance|"
    r"bill of sale|closing|assignment|wholesale)\b",
    re.I,
)
_NO_BILL = re.compile(
    r"\b(?:don't|dont|do not|no|without|never|avoid|zero|not)\b[^.!?;]{0,48}"
    r"\b(?:bill(?:s|ed|ing)?|invoic(?:e|es|ed|ing)|fees?|billable)\b",
    re.I,
)
_BILL_OK = re.compile(
    r"\b(?:bill me|bill us|you can bill|billing is (?:fine|ok|okay|approved)|"
    r"(?:use|spend|approve|authorize)\b[^.!?;]{0,25}\b(?:usage|credits))\b",
    re.I,
)
# Kept for callers that still match the older, narrower billing phrases.
_OUR_BILL = (
    r"(?:me|us|(?:my|our)(?:\s+[\w'-]+){0,4}\s+(?:accounts?|cards?|company|invoices?|usage|credits?|plan)"
    r"|(?:this|that)(?:\s+[\w'-]+){0,3}\s+(?:accounts?|cards?))"
)
BILLED_US = (
    r"(?:(?:bill(?:ing|ed)?|invoic(?:e|es|ed|ing))\s+" + _OUR_BILL + r"\b|(?:no|zero)\s+billing\b"
    r"|bill(?:ing)?\s+for (?:this|the)(?:\s+(?:request|job|run|lookup))?"
    r"|billable(?:\s+(?:lookups?|opens?|pulls?|reads?|work|requests?|usage|data|details?))?)"
)
REFUSE = re.compile(
    r"\b(?:don't|dont|do not|no|without|never|avoid|zero)\b[^.!?;]{0,40}"
    r"\b(?:spend\w*|usage|credits?|paid|charg\w*|cost(?:s|ing)? (?:me|us|anything)|" + BILLED_US + r")\b"
    r"|\b(?:without|don't|dont|do not|never|avoid) open(?:ing)? (?:any |a |the )?(?:paid |property |siftmap )*details?\b"
    r"|\bspend(?:ing)? (?:nothing|zero|none|\$?0\b)"
    r"|\b(?:no|without|never|avoid) billing\b"
    r"|\bfree (?:records?|opens?|reads?|data) only\b|\bonly (?:use )?free (?:data|reads?|records?)\b",
    re.I,
)
ASK_FIRST = "the operator set a rule to be asked before any property usage is spent"
MOVED = "the DataSift account changed after the operator asked for this"
_CURRENT: ContextVar[dict | None] = ContextVar("usage_policy", default=None)


def _words(text: str) -> str:
    return " ".join(str(text or "").replace("’", "'").split())


def _clauses(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[.!?;\n]+", _words(text)) if part.strip()]


def our_billing(text: str) -> bool:
    """True when a clause talks about billing or fees for our work, not a deal-side bill."""
    return any(_BILLING.search(clause) and not _DEAL_BILL.search(clause) for clause in _clauses(text))


def refuses(text: str) -> bool:
    words = _words(text)
    if REFUSE.search(words):
        return True
    return any(_NO_BILL.search(clause) and not _DEAL_BILL.search(clause) for clause in _clauses(words))


def billing_open(text: str) -> bool:
    """They brought up our billing without authorizing it and without refusing it. Ask first."""
    words = _words(text)
    return our_billing(words) and not refuses(words) and not _BILL_OK.search(words)


def moved(saved: dict) -> bool:
    """A different DataSift account is connected than when this was asked for, previewed or approved. Only the one-way id
    from account_id() is ever saved. Work saved before that was added has none, and runs as it did."""
    return saved.get("account") is not None and saved["account"] != account_id()


def policy(payload: dict) -> dict:
    """{"refused": bool, "cap": int | None, "reason": str}. A refusal anywhere up the chain wins."""
    inherited = dict(payload.get("usage") or {}) if isinstance(payload.get("usage"), dict) else {}
    refused = bool(inherited.get("refused"))
    reason = str(inherited.get("reason") or "")
    if not refused and moved(payload):
        refused, reason = True, MOVED
    if not refused and payload.get("operator_id"):
        from . import asks, jobs  # both read refusals through this module

        said = [str(part) for part in (payload.get("text"), payload.get("asked"), *(payload.get("additions") or [])) if part]
        if any(refuses(part) for part in said):
            refused, reason = True, "the operator said not to spend property usage or credits"
        elif any(asks.holds_spending(part) or asks.spending(part) for part in said):
            refused, reason = True, "the operator wants to approve property usage first, or free data only"
        elif {"start", "spend"} & set(jobs.held_back(payload, payload.get("args"), str(payload.get("tool") or ""))):
            refused, reason = True, ASK_FIRST
    cap = inherited.get("cap")
    cap = 0 if refused else (int(cap) if isinstance(cap, int) and cap >= 0 else None)
    return {"refused": refused, "cap": cap, "reason": reason}


def current() -> dict:
    """The running task's policy, for stamping onto delegated work and background jobs."""
    found = _CURRENT.get()
    out = dict(found) if found else {"refused": False, "cap": None, "reason": ""}
    allowance = Account.detail_allowance()
    if allowance is not None and not out["refused"]:
        left = allowance.left()
        out["cap"] = left if out["cap"] is None else min(out["cap"], left)
    return out


def stamp(payload: dict) -> dict:
    """Carry the parent's refusal or remaining cap into a child task's payload."""
    here = current()
    if here["refused"] or here["cap"] is not None:
        payload["usage"] = {k: here[k] for k in ("refused", "cap", "reason")}
    return payload


@contextlib.contextmanager
def scope(payload: dict):
    """Enforce the task's policy for everything it runs, including nested skills and threads."""
    rule = policy(payload or {})
    token = _CURRENT.set(rule)
    try:
        if rule["refused"] or rule["cap"] is not None:
            with Account.detail_budget(rule["cap"] or 0, rule["reason"] if rule["refused"] else "") as allowance:
                yield allowance
        else:
            yield None
    finally:
        _CURRENT.reset(token)


def receipt(allowance) -> dict:
    """Estimated and actual metered opens for the task's evidence."""
    if allowance is None:
        return {}
    return {"usage_requested": allowance.estimated, "usage_reserved": allowance.used,
            "usage_limit": allowance.limit, **({"usage_refused": True} if allowance.reason else {})}


def may_spend(args: dict, *, default: bool) -> bool:
    """A skill's own spend flag, overridden by the task's refusal. Omitted means `default`."""
    if current()["refused"]:
        return False
    flag = args.get("spend_usage")
    return default if flag is None else flag is True
