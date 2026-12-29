"""Okaloosa County probate. ClerkQuest docket.

The search is public. Formal administration and both summary administrations.
Logged in, a public or non-public file opens. Logged out, case documents
do not. A gold lock with an email box is a request, and this pull skips it.
This pull records the case and the parties. It does not add a DataSift row.
The house is in the petition, not the docket.

    python states/florida/okaloosa/okaloosa_probates.py
    python states/florida/okaloosa/okaloosa_probates.py --from 12/1/26 --to 12/12/26

The browser leaves through Apify when APIFY_TOKEN is set, one sticky IP for
the whole run. ClerkQuest login is Turnstile. 2Captcha solves it on that same
IP. A row that asks for an email is left alone.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SEARCH = "https://clerkapps.okaloosaclerk.com/ClerkQuest/"
LOGIN = SEARCH + "Account/Login"
# Deal filings. Caveat, curatorship, trust, and property-without-administration stay out.
CASE_TYPES = {
    "279": "CP - Formal Administration",
    "360": "CP - Summary Administration > $1,000",
    "356": "CP - Summary Administration < $1,000",
}
CASE_RX = re.compile(r"\d{4}-C[AP]-\d+")
FILE_RX = re.compile(r"\d{2}-\d{6}-[A-Z]{2}")


def file_aliases(number: str) -> list[str]:
    """Try a foreign file number as a few ClerkQuest shapes. A miss is not this county."""
    if not FILE_RX.fullmatch(number):
        return [number]
    year, seq, kind = number.split("-")
    prefix = "CP" if kind == "ES" else kind
    full = "20" + year
    return [
        f"{full}-{prefix}-{seq}",
        f"{full}-{prefix}-{seq}-F",
        f"{full}-{prefix}-{seq}-C",
        number,
    ]
# Formal and summary. Not homestead, exempt property, or discharge.
ADMIN_RX = re.compile(r"petition for (summary )?administration\b", re.I)
APP = Path(__file__).resolve().parents[3]
COUNTY = Path(__file__).resolve().parent
sys.path.insert(0, str(APP))
from states.keep import clear_downloads, output_dir  # noqa: E402

OUT_DIR = output_dir(COUNTY)

PARSE_CASE = """() => {
  const text = document.body.innerText;
  const grab = (label) => {
    const m = text.match(new RegExp(label + ":\\\\n([^\\\\n]+)"));
    return m ? m[1].trim() : "";
  };
  const parties = [];
  for (const table of document.querySelectorAll("table")) {
    const head = (table.innerText || "").slice(0, 120);
    if (!head.includes("Attorney")) continue;
    for (const tr of table.querySelectorAll("tr")) {
      const td = [...tr.querySelectorAll("td")].map((x) => x.innerText.trim());
      if (!td[0] || td[0] === "Name") continue;
      parties.push({ name: td[0], type: td[1] || "" });
    }
  }
  const seen = new Set();
  const docket = [];
  for (const td of document.querySelectorAll("td.dDescription")) {
    const tr = td.parentElement;
    const description = td.innerText.trim().replace(/\\s+/g, " ");
    const when = (tr.querySelector(".dDate") || {}).innerText || "";
    const key = when + "|" + description;
    if (seen.has(key)) continue;
    seen.add(key);
    const icon = tr.querySelector("span.glyphicons");
    const cls = icon ? icon.className : "";
    const title = icon ? (icon.getAttribute("data-original-title") || "") : "";
    const view = tr.querySelector("a[href]");
    let access = "listed";
    // VOR-key is also on public files. The row class is what closes it.
    if (tr.classList.contains("unclickable") || /message-lock|gl-blue|gl-red/.test(cls)) access = "view on request";
    else if (icon || (view && /document|view|image|pdf/i.test(view.getAttribute("href") || ""))) access = "viewable";
    else if (/public document|non-public/i.test(title)) access = "viewable";
    docket.push({
      date: when.trim(),
      description,
      pages: ((tr.querySelector(".dPageCount") || {}).innerText || "").trim(),
      access,
    });
  }
  return {
    case_type: grab("Case Type"),
    filed: grab("Date Filed"),
    location: grab("Location"),
    ucn: grab("UCN"),
    status: grab("Status"),
    parties,
    docket,
  };
}"""


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def fmt(day: date) -> str:
    return f"{day.month}/{day.day}/{day.year % 100:02d}"


def post_run(
    started: str,
    finished: str,
    records: int,
    detail: str,
    blocked: bool,
    costs: list | None = None,
) -> None:
    base = os.environ.get("SIFTFTM_URL", "").strip().rstrip("/") or "http://localhost:8788"
    payload = {
        "started": started,
        "finished": finished,
        "committed": False,
        "blocked": blocked,
        "stages": [
            {
                "name": "okaloosa_probate",
                "status": "blocked" if blocked else "ok",
                "detail": detail,
                "records": records,
                "uploaded": 0,
                "seconds": 0,
            }
        ],
        "costs": costs or [],
    }
    try:
        req = urllib.request.Request(
            base + "/api/runs",
            data=json.dumps(payload).encode(),
            headers={"content-type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=5)
    except (OSError, urllib.error.URLError) as exc:
        print(f"SiftFTM page did not take the run: {exc}")


def blocked(page) -> str:
    text = page.inner_text("body")[:2000].lower()
    if "just a moment" in text or "cf-turnstile" in text or "you are not permitted" in text:
        return "Cloudflare or an IP block. This run needs 2Captcha and Apify Proxy."
    return ""


def _sitekey(page) -> str:
    script = """() => {
      const el = document.querySelector("[data-sitekey]");
      return el ? el.getAttribute("data-sitekey") : "";
    }"""
    found = page.evaluate(script) or ""
    if found:
        return found
    for frame in page.frames:
        try:
            found = frame.evaluate(script) or ""
        except Exception:
            continue
        if found:
            return found
    return ""


def clear_turnstile(page, proxy: dict | None = None) -> None:
    """Wait for Turnstile to clear on its own, then pay 2Captcha if it does not."""
    from playwright.sync_api import TimeoutError as PwTimeout

    try:
        page.wait_for_function(
            """() => {
              const el = document.querySelector('[name="cf-turnstile-response"]');
              return !!(el && el.value.length > 20);
            }""",
            timeout=8000,
        )
        return
    except PwTimeout:
        pass
    key = os.environ.get("CAPTCHA_API_KEY", "").strip()
    if not key:
        raise SystemExit(
            "ClerkQuest login is behind Cloudflare Turnstile and it did not clear. "
            "That solve is a 2Captcha account: CAPTCHA_API_KEY in .env."
        )
    sitekey = _sitekey(page)
    if not sitekey:
        raise SystemExit("Turnstile is on the login page and did not render a sitekey.")
    import sys
    sys.path.insert(0, str(APP / "src"))
    import captcha_api
    import spend

    try:
        token, cost = captcha_api.solve_turnstile(key, page.url, sitekey, proxy)
    except captcha_api.CaptchaError as exc:
        raise SystemExit(f"2Captcha refused the Turnstile solve: {exc}") from None
    spend.note_captcha(cost)
    page.evaluate(
        """(token) => {
          let el = document.querySelector('[name="cf-turnstile-response"]');
          if (!el) {
            el = document.createElement("input");
            el.type = "hidden";
            el.name = "cf-turnstile-response";
            document.querySelector("form").appendChild(el);
          }
          el.value = token;
          el.dispatchEvent(new Event("input", { bubbles: true }));
          el.dispatchEvent(new Event("change", { bubbles: true }));
        }""",
        token,
    )


def clerk_login(page, proxy: dict | None = None) -> str:
    """Sign in with COUNTY_OKALOOSA_CLERK_USER and COUNTY_OKALOOSA_CLERK_PASSWORD.

    The login form has Cloudflare Turnstile. A normal Chrome often clears it.
    A headless browser usually does not, and that is the 2Captcha account.
    """
    user = os.environ.get("COUNTY_OKALOOSA_CLERK_USER", "").strip()
    password = os.environ.get("COUNTY_OKALOOSA_CLERK_PASSWORD", "").strip()
    if not user or not password:
        return "no login in .env"
    page.goto(LOGIN, wait_until="domcontentloaded")
    page.wait_for_selector("#Email")
    clear_turnstile(page, proxy)
    page.fill("#Email", user)
    page.fill("#Password", password)
    page.click("#loginButton")
    page.wait_for_load_state("domcontentloaded")
    if "/account/login" in page.url.lower():
        rejected = page.get_by_text(re.compile("invalid|incorrect|unsuccessful", re.I)).count() > 0
        if rejected:
            raise SystemExit("ClerkQuest rejected the email or password. Nothing in .env was printed.")
        raise SystemExit(
            "ClerkQuest stayed on the login page after Turnstile cleared. "
            "The email or password did not match, and nothing in .env was printed."
        )
    return "logged in"


def reveal_search(page) -> None:
    """The multi-select stays display:none. The date fields are the visible form."""
    page.locator("#ct").wait_for(state="attached", timeout=30000)
    dates = page.locator("#DateFrom")
    if dates.is_visible():
        return
    page.evaluate(
        """() => {
          const hit = [...document.querySelectorAll("a, button")].find((el) => {
            const text = (el.innerText || "").replace(/\\s+/g, " ").trim();
            return /case search|search cases|^search$/i.test(text) && el.offsetParent;
          });
          if (hit) hit.click();
        }"""
    )
    dates.wait_for(state="visible", timeout=15000)


def search(page, start: str, end: str) -> None:
    page.goto(SEARCH, wait_until="domcontentloaded")
    reveal_search(page)
    reason = blocked(page)
    if reason:
        raise SystemExit(reason)
    page.evaluate(
        """(ids) => {
          const sel = document.querySelector('#ct');
          for (const opt of sel.options) opt.selected = ids.includes(opt.value);
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        }""",
        list(CASE_TYPES),
    )
    page.fill("#DateFrom", start)
    page.fill("#DateTo", end)
    page.click("#caseSearch")
    page.wait_for_selector("text=Search Result", timeout=30000)


def search_number(page, number: str) -> bool:
    """One case, any case type. Dates stay empty so an older filing still hits."""
    page.goto(SEARCH, wait_until="domcontentloaded")
    reveal_search(page)
    page.evaluate(
        """() => {
          const sel = document.querySelector("#ct");
          if (!sel) return;
          for (const opt of sel.options) opt.selected = false;
          sel.dispatchEvent(new Event("change", { bubbles: true }));
        }"""
    )
    page.fill("#caseNumber", number)
    page.fill("#DateFrom", "")
    page.fill("#DateTo", "")
    page.click("#caseSearch")
    try:
        page.wait_for_selector("#caseList tbody tr", timeout=20000)
    except Exception:
        return False
    return page.locator("#caseList a").count() > 0


def show_all(page) -> None:
    menu = page.locator("select[name='caseList_length']")
    if menu.count() == 0:
        return
    value = menu.evaluate(
        """(el) => {
          const all = [...el.options].find((o) => o.value === "-1" || /all/i.test(o.text));
          return all ? all.value : "";
        }"""
    )
    if not value:
        return
    menu.select_option(value)
    page.wait_for_timeout(500)


def case_numbers(page) -> list[str]:
    page.wait_for_selector("#caseList tbody tr", timeout=30000)
    show_all(page)
    found: list[str] = []
    rows = page.locator("#caseList tbody tr")
    for i in range(rows.count()):
        link = rows.nth(i).locator("a")
        if link.count() == 0:
            continue
        text = link.first.inner_text().strip()
        if CASE_RX.search(text):
            found.append(text)
    return found


def tidy(raw: dict, number: str) -> dict:
    parties = []
    seen = set()
    for party in raw.get("parties") or []:
        key = (party.get("name"), party.get("type"))
        if not key[0] or key in seen:
            continue
        seen.add(key)
        parties.append({"name": key[0], "type": key[1]})
    decedent = next((p["name"] for p in parties if p["type"].lower() == "decedent"), "")
    death_certificate = any(
        re.search(r"death certificate", row.get("description", ""), re.I) for row in raw.get("docket") or []
    )
    petition = next(
        (row for row in raw.get("docket") or [] if ADMIN_RX.search(row.get("description", ""))),
        None,
    )
    return {
        "case_number": number,
        "case_type": raw.get("case_type") or "",
        "filed": raw.get("filed") or "",
        "location": raw.get("location") or "",
        "ucn": raw.get("ucn") or "",
        "status": raw.get("status") or "",
        "decedent": decedent,
        "death_certificate_filed": death_certificate,
        "parties": parties,
        "petition": petition,
        "docket": raw.get("docket") or [],
        "added": False,
    }


def open_case(page, number: str, start: str, end: str) -> dict:
    link = page.locator("#caseList a", has_text=number)
    if link.count() == 0:
        search(page, start, end)
        show_all(page)
        link = page.locator("#caseList a", has_text=number)
    link.first.click()
    page.wait_for_selector("text=Case Header", timeout=30000)
    try:
        page.wait_for_selector("td.dDescription", timeout=5000)
    except Exception:
        pass
    raw = page.evaluate(PARSE_CASE)
    back = page.get_by_role("link", name="Return")
    if back.count():
        back.first.click()
        page.wait_for_selector("#caseList", timeout=30000)
        show_all(page)
    else:
        search(page, start, end)
        show_all(page)
    return tidy(raw, number)


ROW_SCAN = """() => {
  const seen = new Set();
  const rows = [];
  for (const td of document.querySelectorAll("td.dDescription")) {
    const tr = td.closest("tr");
    const text = td.innerText.replace(/\\s+/g, " ").trim();
    const icon = tr.querySelector("span.glyphicons");
    const cls = icon ? String(icon.className) : "";
    const title = icon ? (icon.getAttribute("data-original-title") || "") : "";
    const version = ((tr.querySelector(".hDocVersionId") || {}).innerText || "").trim();
    const key = version || text;
    const sealed = /message-lock|gl-blue|gl-red/.test(cls) || /confidential|sealed|request pending/i.test(title);
    const file = !tr.classList.contains("unclickable");
    if (seen.has(key) && !file) continue;
    seen.add(key);
    const content = icon ? (icon.getAttribute("data-content") || "") : "";
    const hrefs = [...content.matchAll(/href\\s*=\\s*["']([^"']+)["']/gi)].map((m) => m[1].split("?")[0]);
    rows.push({
      text: text.slice(0, 140),
      title,
      sealed,
      file,
      death: /death certificate/i.test(text),
      version,
      hrefs,
    });
  }
  const clicks = [];
  if (window.jQuery) {
    const ev = window.jQuery._data(document, "events") || {};
    for (const handler of ev.click || []) {
      if (handler.selector) clicks.push(handler.selector);
    }
  }
  for (const tr of document.querySelectorAll("tr.docketRec")) {
    if (tr.classList.contains("unclickable")) continue;
    const text = (tr.innerText || "").replace(/\\s+/g, " ").trim();
    const version = ((tr.querySelector(".hDocVersionId") || {}).innerText || "").trim();
    const anchor = tr.querySelector("a[href]");
    const href = anchor ? (anchor.getAttribute("href") || "").split("?")[0] : "";
    rows.push({
      text: text.slice(0, 140),
      title: "clickable row",
      sealed: false,
      file: true,
      death: /death certificate/i.test(text),
      version: version || href || text.slice(0, 40),
      hrefs: href ? [href] : [],
    });
  }
  const raw = [...document.querySelectorAll("tr.docketRec")];
  const sample = raw.find((tr) => !tr.classList.contains("unclickable"));
  let sampleHtml = "";
  if (sample) {
    const clone = sample.cloneNode(true);
    clone.querySelectorAll(".hSessionId").forEach((el) => { el.textContent = ""; });
    sampleHtml = clone.outerHTML.replace(/[^\\s"'<>]+@[^\\s"'<>]+/g, "").slice(0, 2500);
  }
  return {
    rows,
    clicks,
    sampleHtml,
    rawRows: raw.length,
    rawClickable: raw.filter((tr) => !tr.classList.contains("unclickable")).length,
  };
}"""

def _back_to_results(page, start: str, end: str) -> None:
    back = page.get_by_role("link", name="Return")
    if back.count():
        back.first.click()
        page.wait_for_selector("#caseList", timeout=30000)
        show_all(page)
        return
    search(page, start, end)
    show_all(page)


def signed_in(page) -> bool:
    return page.get_by_role("link", name=re.compile(r"log ?off|log ?out", re.I)).count() > 0


def _pick_open_row(rows: list[dict]) -> dict | None:
    """Signed in, a file opens. Sealed, confidential, and death certificates stay closed."""
    open_rows = [row for row in rows if row["file"] and not row["sealed"] and not row["death"] and row["version"]]
    petition = next((row for row in open_rows if re.search(r"petition", row["text"], re.I)), None)
    return petition or (open_rows[0] if open_rows else None)


def peek_document(page, start: str, end: str) -> str:
    """Open one case document that is already viewable for a signed-in user."""
    if not signed_in(page):
        raise SystemExit("The case list loaded without a Log off link. Documents stay closed until the login holds.")
    numbers = case_numbers(page)
    if not numbers:
        raise SystemExit("The search returned no cases.")
    pdf = {"body": b"", "path": "", "note": ""}
    hits: list[str] = []

    def keep(response) -> None:
        path = response.url.split("?", 1)[0]
        ctype = (response.headers.get("content-type") or "").lower()
        interesting = "pdf" in ctype or path.lower().endswith(".pdf") or "/docview" in path.lower()
        if not interesting:
            return
        if path not in hits:
            hits.append(path)
        try:
            body = response.body()
        except Exception:
            return
        if body[:5] == b"%PDF-":
            pdf["body"] = body
            pdf["path"] = path
            return
        if "/docview" in path.lower() and not pdf["note"]:
            text = body.decode("utf-8", "replace")
            text = re.sub(r"eCode=[^&\"'\s]+", "eCode=", text)
            text = re.sub(r"[^\s@]+@[^\s@]+", "", text)
            pdf["note"] = re.sub(r"\s+", " ", text)[:8000]

    page.context.on("response", keep)
    notes: list[str] = []
    for number in numbers[:1]:
        link = page.locator("#caseList a", has_text=number)
        if link.count() == 0:
            continue
        link.first.click()
        page.wait_for_selector("text=Case Header", timeout=30000)
        page.wait_for_selector("td.dDescription", timeout=15000)
        if not signed_in(page):
            raise SystemExit(f"{number} opened, and the Log off link was gone. The document click would be anonymous.")
        scanned = page.evaluate(ROW_SCAN)
        rows = scanned["rows"]
        chosen = _pick_open_row(rows)
        titles = sorted({row["title"] for row in rows if row["title"]})
        if chosen is None:
            notes.append(
                f"{number}: {scanned.get('rawRows', len(rows))} docket rows, "
                f"{scanned.get('rawClickable', 0)} clickable. {', '.join(titles) or 'no row icons'}"
            )
            _back_to_results(page, start, end)
            continue
        pdf["body"] = b""
        pdf["path"] = ""
        pdf["note"] = ""
        anchor = page.locator("tr.docketRec:not(.unclickable) a.dDescription").filter(has_text=ADMIN_RX).first
        if anchor.count() == 0:
            return f"{number} has no viewable Petition for Administration. Other petitions were left closed."
        href = anchor.get_attribute("href") or ""
        label = (anchor.inner_text() or "").replace("\n", " ").strip()[:120]
        if href.startswith("/"):
            href = "https://clerkapps.okaloosaclerk.com" + href
        opened = page.context.request.get(href, timeout=30000)
        body = opened.body()
        if body[:5] == b"%PDF-":
            return f"{number} opened while signed in ({len(body)} bytes). {label} The PDF was not kept."
        ctype = (opened.headers.get("content-type") or "").split(";")[0]
        return (
            f"{number} signed in. {label}. DocView {opened.status} {ctype}, "
            f"query {'yes' if 'eCode=' in href else 'no'}, {len(body)} bytes."
        )
    return "Signed in. No viewable file returned a PDF. " + " | ".join(notes)


def find_open(page, start: str, end: str, cap: int) -> str | None:
    """Skip request rows. Save the first file that opens while signed in."""
    search(page, start, end)
    numbers = case_numbers(page)[:cap]
    print(f"{start} to {end}: {len(numbers)} cases checked for an open document")
    saved = peek_document(page, start, end) if numbers else None
    if saved and "opened while signed in" in saved:
        return saved
    return None


def try_petition(page, number: str, start: str, end: str) -> str:
    """Open one summary-administration petition. A view-on-request row is requested once, not the whole docket."""
    link = page.locator("#caseList a", has_text=number)
    if link.count() == 0:
        raise SystemExit(f"{number} was not in the search results.")
    link.first.click()
    page.wait_for_selector("text=Case Header", timeout=30000)
    page.wait_for_selector("td.dDescription", timeout=15000)
    found = page.evaluate(
        """() => {
          const td = [...document.querySelectorAll("td.dDescription")].find((el) =>
            /petition for summary administration/i.test(el.innerText)
          );
          if (!td) return null;
          const tr = td.parentElement;
          const anchor = [...tr.querySelectorAll("a")].find((el) => el.getAttribute("href"));
          const box = tr.querySelector('input[type="checkbox"]');
          return {
            text: td.innerText.replace(/\\s+/g, " ").trim().slice(0, 180),
            linkPath: anchor ? (anchor.getAttribute("href") || "").split("?")[0] : "",
            box: box ? (box.getAttribute("name") || box.id || "checkbox") : "",
          };
        }"""
    )
    if not found:
        raise SystemExit(f"{number} has no Petition for Summary Administration on the docket.")
    print(found["text"])
    pdf = {"body": b""}

    def keep_pdf(response) -> None:
        ctype = (response.headers.get("content-type") or "").lower()
        if "pdf" not in ctype and not response.url.lower().split("?", 1)[0].endswith(".pdf"):
            return
        try:
            pdf["body"] = response.body()
        except Exception:
            return

    page.on("response", keep_pdf)
    row = page.locator("td.dDescription", has_text=re.compile(r"Petition For Summary Administration", re.I)).first
    row_scope = row.locator("xpath=ancestor::tr[1]")
    if found["linkPath"]:
        row_scope.locator("a").first.click()
        page.wait_for_timeout(4000)
    elif found["box"]:
        page.evaluate(
            """() => {
              for (const box of document.querySelectorAll('input[type="checkbox"]')) box.checked = false;
            }"""
        )
        row_scope.locator('input[type="checkbox"]').first.check()
        icon = row_scope.locator("span.glyphicons")
        if icon.count():
            icon.first.click()
            page.wait_for_timeout(2000)
        request = page.get_by_role("button", name=re.compile(r"request|add to cart|view doc", re.I))
        if request.count() == 0:
            request = page.get_by_role("link", name=re.compile(r"request doc|add to cart", re.I))
        if request.count() == 0:
            raise SystemExit(
                f"{number} petition row has a request box and no request button. " + found["text"]
            )
        request.first.click()
        page.wait_for_timeout(3000)
    else:
        raise SystemExit(f"{number} petition row has no link and no request box. " + found["text"])
    if pdf["body"][:5] == b"%PDF-":
        return f"{number} petition read ({len(pdf['body'])} bytes). The PDF was not kept. Nothing added."
    note = page.inner_text("body")
    interesting = [
        line.strip()
        for line in note.splitlines()
        if re.search(r"request|cart|e-?mail|non-public|view on request|submitted|document", line, re.I)
    ]
    clipped = " ".join(interesting[:8])[:400]
    return f"{number} did not return a PDF. {clipped or found['text']}"


def _pdf_text(body: bytes) -> str:
    """Text layer only. The bytes are not written to disk."""
    import io
    import pypdf
    reader = pypdf.PdfReader(io.BytesIO(body))
    text = "\n".join((page.extract_text() or "") for page in reader.pages[:8])
    text = re.sub(r"\d{3}-\d{2}-\d{4}", "[SSN]", text)
    return text


def _admin_facts(parties: list[dict], text: str) -> dict:
    decedent = next((p["name"] for p in parties if re.search(r"decedent", p.get("type") or "", re.I)), "")
    spouse = [
        {"name": p["name"], "type": p["type"]}
        for p in parties
        if re.search(r"spouse|wife|husband", p.get("type") or "", re.I)
    ]
    # "surviving spouse, if any" is boilerplate. "was not married" is the answer.
    if re.search(r"was not married|not married", text, re.I):
        spouse = []
    elif not spouse and re.search(r"\b(wife|husband)\b", text, re.I):
        spouse = [{"name": "", "type": "named in the petition"}]
    property_lines = [
        re.sub(r"\s+", " ", line).strip()
        for line in text.splitlines()
        if re.search(r"real property|homestead|\d+\s+\w+\s+(st|street|ave|avenue|rd|road|dr|drive|blvd|ln|lane|ct|way)\b", line, re.I)
    ]
    return {
        "decedent": decedent,
        "spouse": spouse,
        "property_lines": property_lines[:8],
    }


def _result_line(page) -> str:
    links = page.locator("#caseList a")
    shown = []
    if links.count():
        shown = links.evaluate_all("(els) => els.slice(0, 6).map((el) => el.innerText.trim())")
    box = page.locator("#caseList")
    text = box.inner_text() if box.count() else ""
    text = re.sub(r"\S+@\S+", "", text)
    bits = [line.strip() for line in text.splitlines() if line.strip()]
    return f"links={shown} table={' | '.join(bits[:8])[:280]}"


def probe_benchmark(page, number: str) -> str:
    """Benchmark is the site the July pulls used. Print the search form, then one search."""
    url = "https://clerkapps.okaloosaclerk.com/benchmarkweb2/Home.aspx/Search"
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
    except Exception as exc:
        return f"benchmark: {type(exc).__name__}"
    status = response.status if response else 0
    fields = page.evaluate(
        """() => [...document.querySelectorAll("input, select, button")].slice(0, 40).map((el) => ({
          tag: el.tagName, id: el.id, name: el.name, type: el.type || ""
        }))"""
    )
    line = f"benchmark {status} {page.title()} fields={fields}"
    print(line)
    box = page.locator("input[id*='CaseNumber' i], input[name*='CaseNumber' i]")
    if box.count() == 0 or not number:
        return line
    box.first.fill(number)
    button = page.get_by_role("button", name=re.compile(r"search", re.I))
    if button.count() == 0:
        button = page.locator("input[type='submit'], button[type='submit']")
    if button.count():
        button.first.click()
        page.wait_for_timeout(4000)
    text = re.sub(r"\S+@\S+", "", page.inner_text("body"))
    bits = [part.strip() for part in text.splitlines() if part.strip()]
    found = f"after search: {' | '.join(bits[:14])[:400]}"
    print(found)
    return line + "\n" + found


def probe_file(page, number: str) -> str:
    """Try the ClerkQuest formats, then the citation box, for one file number."""
    year, seq, kind = number.split("-")
    full = "20" + year
    tries = [
        ("#caseNumber", f"{full}-{kind}-{seq}-F"),
        ("#caseNumber", f"{full}-{kind}-{seq}"),
        ("#caseNumber", f"{full} {kind} {seq} F"),
        ("#caseNumber", f"{full}-{kind}-{seq}-F-O"),
        ("#citationNumber", number),
        ("#citationNumber", seq),
    ]
    lines = []
    for field, value in tries:
        page.goto(SEARCH, wait_until="domcontentloaded")
        reveal_search(page)
        page.evaluate(
            """() => {
              const sel = document.querySelector("#ct");
              if (!sel) return;
              for (const opt of sel.options) opt.selected = false;
              sel.dispatchEvent(new Event("change", { bubbles: true }));
            }"""
        )
        page.fill("#caseNumber", "")
        page.fill("#citationNumber", "")
        page.fill(field, value)
        page.fill("#DateFrom", "")
        page.fill("#DateTo", "")
        page.click("#caseSearch")
        try:
            page.wait_for_selector("#caseList tbody tr", timeout=20000)
        except Exception:
            lines.append(f"{field} {value}: no table")
            continue
        lines.append(f"{field} {value}: {_result_line(page)}")
        print(lines[-1])
    return "\n".join(lines)


def read_cases(page, raw: str) -> str:
    """Search each case number. Open only a petition for administration."""
    numbers = [part.strip() for part in re.split(r"[\s,]+", raw) if part.strip()]
    found: list[dict] = []
    for number in numbers:
        row = _read_case(page, number)
        found.append(row)
        print(row["line"])
    opened = sum(1 for row in found if row.get("opened"))
    return f"{len(found)} cases searched, {opened} administration petitions opened. Nothing added."


def _read_case(page, number: str, submit: bool = False) -> dict:
    row: dict = {"case_number": number, "opened": False, "line": f"{number}: not searched"}
    if not (CASE_RX.search(number) or FILE_RX.fullmatch(number)):
        row["line"] = f"{number}: not a case number"
        return row
    opened_as = ""
    for candidate in file_aliases(number):
        if not search_number(page, candidate):
            continue
        exact = page.locator("#caseList a", has_text=candidate)
        links = page.locator("#caseList a")
        pick = exact if exact.count() else links if links.count() == 1 else None
        if pick is None:
            continue
        opened_as = pick.first.inner_text().strip()
        pick.first.click()
        break
    if not opened_as:
        row["line"] = f"{number}: no search hit"
        return row
    row["clerk_case"] = opened_as
    page.wait_for_selector("text=Case Header", timeout=30000)
    page.wait_for_selector("td.dDescription", timeout=15000)
    raw = page.evaluate(PARSE_CASE)
    tidy_row = tidy(raw, number)
    parties = tidy_row["parties"]
    row.update({
        "case_type": tidy_row["case_type"],
        "decedent": tidy_row["decedent"],
        "parties": parties,
        "death_certificate_filed": tidy_row["death_certificate_filed"],
    })
    link = page.locator("tr.docketRec:not(.unclickable) a.dDescription").filter(has_text=ADMIN_RX)
    locked = page.locator("tr.docketRec.unclickable").filter(has_text=ADMIN_RX)
    if link.count() == 0:
        state = "locked" if locked.count() else "not on the docket"
        if state == "locked" and submit:
            sent = _submit_locked(page)
            row["petition"] = sent
            row["requested"] = sent == "submitted"
            row["line"] = (
                f"{number}: {tidy_row['case_type'] or 'no type'}. "
                f"Decedent {tidy_row['decedent'] or 'not on the header'}. Request {sent}."
            )
            return row
        row["petition"] = state
        row["line"] = (
            f"{number}: {tidy_row['case_type'] or 'no type'}. "
            f"Decedent {tidy_row['decedent'] or 'not on the header'}. Petition for administration {state}."
        )
        return row
    href = link.first.get_attribute("href") or ""
    label = re.sub(r"\s+", " ", link.first.inner_text()).strip()[:120]
    if href.startswith("/"):
        href = "https://clerkapps.okaloosaclerk.com" + href
    opened = page.context.request.get(href, timeout=30000)
    body = opened.body()
    if body[:5] != b"%PDF-":
        row["petition"] = f"link returned {opened.status}"
        row["line"] = f"{number}: {label} did not return a PDF ({opened.status})."
        return row
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    text = _pdf_text(body)
    facts = _admin_facts(parties, text)
    row.update({
        "opened": True,
        "petition": label,
        **facts,
    })
    if facts["decedent"]:
        row["decedent"] = facts["decedent"]
    spouse = ", ".join(f"{item['type']} {item['name']}".strip() for item in facts["spouse"]) or "no spouse on the header"
    house = "property language in the petition" if facts["property_lines"] else "no property line in the text"
    row["line"] = f"{number}: {label}. Decedent {row['decedent'] or 'not named'}. {spouse}. {house}."
    return row


QUEUE = OUT_DIR / "requests.json"
# Formal petitions already known to be locked. The daily run asks for these until they open.
BACKLOG = ("2026-CP-001567-F", "2026-CP-001616-F", "2026-CP-001627-F")


def _load_queue() -> list[dict]:
    if not QUEUE.exists():
        return []
    try:
        data = json.loads(QUEUE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _save_queue(_rows: list[dict]) -> None:
    """The queue lives for this run. It is not written to disk."""
    return None


def _remember(queue: list[dict], row: dict) -> None:
    item = next((saved for saved in queue if saved.get("case_number") == row["case_number"]), None)
    if item is None:
        item = {"case_number": row["case_number"], "requested_on": ""}
        queue.append(item)
    item["decedent"] = row.get("decedent") or item.get("decedent") or ""
    item["checked_on"] = date.today().isoformat()
    if row.get("opened"):
        item["status"] = "opened"
    elif row.get("requested"):
        item["status"] = "requested"
        item["requested_on"] = item.get("requested_on") or date.today().isoformat()
    elif row.get("petition") == "not on the docket":
        item["status"] = "missing"
    elif row.get("petition") == "locked":
        item["status"] = item.get("status") or "locked"


def _submit_locked(page) -> str:
    """Check only the administration petition, then send the ClerkQuest login email."""
    email = os.environ.get("COUNTY_OKALOOSA_CLERK_USER", "").strip()
    if "@" not in email:
        return "not sent, login email missing"
    ready = page.evaluate(
        """() => {
          const rx = /petition for (summary )?administration\\b/i;
          for (const box of document.querySelectorAll("input.cbVor")) box.checked = false;
          const tr = [...document.querySelectorAll("tr.docketRec")].find((row) =>
            row.classList.contains("unclickable") && rx.test(row.innerText || "")
          );
          if (!tr) return { ok: false, reason: "no locked administration petition" };
          const box = tr.querySelector("input.cbVor");
          if (!box) return { ok: false, reason: "no request checkbox" };
          box.click();
          const btn = document.querySelector("#showVors");
          return { ok: !!btn, disabled: btn ? !!btn.disabled : true };
        }"""
    )
    if not ready["ok"]:
        return ready["reason"]
    if ready["disabled"]:
        return "request button stayed disabled"
    button = page.locator("#showVors")
    button.click()
    try:
        page.wait_for_selector("#submitVors", state="visible", timeout=15000)
        field = page.locator("#VOREmail:enabled")
        if field.count() and "@" not in (field.first.input_value() or ""):
            field.first.fill(email)
            field.first.dispatch_event("input")
        submit = page.locator("#submitVors").locator("visible=true")
        page.wait_for_timeout(400)
        if submit.count() == 0:
            return "no submit button"
        if submit.first.is_disabled():
            return "submit stayed disabled"
        submit.first.click()
        page.wait_for_timeout(4000)
    except Exception as exc:
        reason = re.sub(r"\S+@\S+", "", str(exc).splitlines()[0])[:160]
        return f"failed: {reason}"
    if page.locator("#submitVors").locator("visible=true").count():
        return "modal still open"
    return "submitted"


def run_daily(page, start: str, end: str) -> str:
    """Recheck waiting cases, pull the new day, and request a locked administration petition."""
    queue = _load_queue()
    lines: list[str] = []
    for item in queue:
        if item.get("status") not in ("requested", "missing", "locked"):
            continue
        row = _read_case(page, item["case_number"], submit=item.get("status") != "requested")
        _remember(queue, row)
        if row.get("opened"):
            lines.append("unlocked " + row["line"])
        else:
            lines.append(row["line"])
        print(lines[-1])
    search(page, start, end)
    show_all(page)
    try:
        numbers = case_numbers(page)
    except Exception:
        numbers = []
    for number in list(numbers) + [number for number in BACKLOG if number not in numbers]:
        saved = next((item for item in queue if item.get("case_number") == number), None)
        if saved and saved.get("status") in ("requested", "opened"):
            continue
        try:
            row = _read_case(page, number, submit=True)
        except Exception:
            row = {"case_number": number, "opened": False, "petition": "failed", "line": f"{number}: request failed"}
        _remember(queue, row)
        lines.append(row["line"])
        print(lines[-1])
    _save_queue(queue)
    opened = sum(1 for item in queue if item.get("status") == "opened")
    waiting = sum(1 for item in queue if item.get("status") == "requested")
    return (
        f"{start} to {end}: {len(numbers)} new cases. "
        f"{opened} petitions read, {waiting} waiting on the clerk. Nothing added."
    )


def main() -> None:
    load_env(APP / ".env")
    parser = argparse.ArgumentParser(description="Okaloosa probate docket")
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--from", dest="start", default="")
    parser.add_argument("--to", dest="end", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--cases", default="", help="Comma-separated case numbers. Opens only a petition for administration.")
    parser.add_argument("--probe", default="", help="Try ClerkQuest formats for one file number. Prints the result table only.")
    parser.add_argument("--benchmark", default="", help="Open Benchmark search and print the form fields for one file number.")
    parser.add_argument("--daily", action="store_true", help="Yesterday's new cases, plus a recheck of requests.")
    parser.add_argument("--request", default="", help="Submit the request for this case's administration petition.")
    parser.add_argument("--case", default="", help="Open this case and try its summary petition")
    parser.add_argument("--find-open", action="store_true", help="Save the first document that is not locked")
    parser.add_argument("--peek", action="store_true", help="Open one logged-in document and record what the click does")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--no-proxy", action="store_true", help="Use this computer. The default is a proxy.")
    args = parser.parse_args()
    today = date.today()
    if args.daily and not args.start:
        start = fmt(today - timedelta(days=1))
        end = start
    else:
        start = args.start or fmt(today - timedelta(days=args.days))
        end = args.end or fmt(today)
    started = datetime.now(timezone.utc).isoformat()
    meter = _open_meter()

    from playwright.sync_api import Error as PwError
    from playwright.sync_api import sync_playwright

    try:
        records, detail, path = _pull(sync_playwright, PwError, args, start, end, today)
    except (SystemExit, Exception) as exc:
        _close_meter(started, meter, 0, str(exc).splitlines()[0][:500], blocked=True)
        raise
    _close_meter(started, meter, records, detail, blocked=False)
    print(detail)
    print(path)


def _open_meter() -> dict | None:
    try:
        import sys
        sys.path.insert(0, str(APP / "src"))
        import spend
        return spend.snapshot()
    except Exception:
        return None


def _close_meter(started: str, meter: dict | None, records: int, detail: str, blocked: bool) -> None:
    costs: list = []
    if meter is not None:
        try:
            import spend
            costs = spend.charge(meter, spend.snapshot(), [("okaloosa_probate", records)])
        except Exception:
            costs = []
    post_run(started, datetime.now(timezone.utc).isoformat(), records, detail, blocked, costs)


def _egress() -> dict | None:
    import sys
    sys.path.insert(0, str(APP / "src"))
    import proxy_resolver
    proxy = proxy_resolver.playwright_proxy("okaloosa")
    if proxy is not None:
        proxy["_group"] = proxy_resolver.chosen_groups
    return proxy


def _pull(playwright, pw_error, args, start: str, end: str, today):
    clear_downloads(COUNTY, OUT_DIR)
    import proxy_resolver
    on_fly = bool(os.environ.get("FLY_APP_NAME", "").strip())
    if args.no_proxy and not on_fly:
        proxy = None
        print("egress: direct (--no-proxy)")
    else:
        proxy = _egress()
    group = (proxy or {}).get("_group", "")
    if proxy:
        print(f"egress: Apify {group}")
    elif proxy is None and not args.no_proxy:
        print(proxy_resolver.direct_reason or "egress: direct")
    with playwright() as browser_factory:
        launch = {"headless": not args.headed}
        if proxy:
            launch["proxy"] = {k: v for k, v in proxy.items() if k != "_group"}
        try:
            browser = browser_factory.chromium.launch(channel="chrome", **launch)
        except pw_error:
            browser = browser_factory.chromium.launch(**launch)
        page = browser.new_page()
        if args.benchmark:
            detail = probe_benchmark(page, args.benchmark.strip())
            browser.close()
            return 1, detail, OUT_DIR
        print(clerk_login(page, proxy))
        if args.daily:
            detail = run_daily(page, start, end)
            browser.close()
            return 1, detail, OUT_DIR
        if args.request:
            row = _read_case(page, args.request.strip(), submit=True)
            queue = _load_queue()
            _remember(queue, row)
            _save_queue(queue)
            browser.close()
            return 1, row["line"], OUT_DIR
        if args.probe:
            detail = probe_file(page, args.probe.strip())
            browser.close()
            return 1, detail, OUT_DIR
        if args.cases:
            detail = read_cases(page, args.cases)
            browser.close()
            return len(re.split(r"[\s,]+", args.cases.strip())), detail, OUT_DIR
        search(page, start, end)
        if args.peek:
            detail = peek_document(page, start, end)
            browser.close()
            return 1, detail, OUT_DIR
        if args.case:
            detail = try_petition(page, args.case, start, end)
            browser.close()
            return 1, detail, OUT_DIR
        if args.find_open:
            spans = [(start, end)] if args.start else [
                (start, end), ("8/1/26", "8/31/26"), ("5/1/26", "5/31/26"), ("1/1/26", "1/31/26"),
            ]
            seen = set()
            detail = ""
            for span in spans:
                if span in seen:
                    continue
                seen.add(span)
                detail = find_open(page, span[0], span[1], args.limit or 12) or ""
                if detail:
                    break
            browser.close()
            if not detail:
                raise SystemExit("No open document in the ranges that were checked. Locked rows were skipped.")
            return 1, detail, OUT_DIR
        numbers = case_numbers(page)
        if args.limit:
            numbers = numbers[: args.limit]
        cases = [open_case(page, number, start, end) for number in numbers]
        browser.close()

    petitions = [c for c in cases if c["petition"]]
    locked = [c for c in petitions if c["petition"].get("access") == "view on request"]
    detail = (
        f"{len(cases)} cases filed {start} to {end}. "
        f"{len(petitions)} petitions, {len(locked)} view on request. Nothing added."
    )
    return len(cases), detail, OUT_DIR


if __name__ == "__main__":
    main()
