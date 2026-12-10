"""Copy DataSift's published customer stories into brain/datasift/case-studies/stories/.

    python scripts/update_case_studies.py

Reads https://www.datasift.ai/cases/case-studies, then each story it lists, and
writes one page per story. Run it again when the website changes. It rewrites
only the story pages and the marked list in all-stories.md, and it never
deletes a page: it tells you when a story has left the website.

Stories hold other people's words and numbers. Read what changed before you
commit it: FIXES and SKIP below hold what we leave out and why.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

SITE = "https://www.datasift.ai"
LIBRARY = "/cases/case-studies"
OUT = Path(__file__).resolve().parent.parent / "brain" / "datasift" / "case-studies"
START, END = "<!-- stories:start -->", "<!-- stories:end -->"
VOID = {"img", "br", "input", "meta", "link", "hr", "source", "path", "wbr"}

# Published stories the agents don't tell: they turn on a seller's private life.
SKIP = {"leslie-luna", "oliver"}

# Headlines that say more than the story does.
HOOKS = {
    "adrian": "Over $100K in two months, then a new solo probate routine",
    "casey-huff": "Just under $330K in equity from four deals in 30 days",
    "jacob-bluestein": "Two years of travel on a three-person team",
    "josh-newman": "13 contracts from 250 owners, about $200K closed and projected",
    "kasim": "Over $100K while keeping his full-time job",
    "kevin-hernandez": "A seven-figure company that leads with texting",
    "mara-garcia": "A $1M year, with four deals from her first five months on DataSift",
    "quentin-jivery": "$458K net in his first seven months",
}

# (page, text on the website, what to say instead). Takes out sellers' private
# details, promises, risky tactics, and lines that don't stand without a quote.
FIXES: list[tuple[str, str, str]] = [
    ("adam-garner", "gets an SMS blast before", "gets a text before"),
    ("alex", " Follow the complete DataSift system from day one and the total lands at $600K or more. The miss is part of the math, and he says it out loud.", ""),
    ("alex", " Alex's own accounting is blunt.", ""),
    ("antione-alana", "direct mail, ringless voicemail, SMS, and cold calling", "mail, texts and calls"),
    ("antione-alana", "finally happened when the smart dialer integration landed and Podio kept changing under them.", "happened when the smart dialer integration landed."),
    ("casey-huff", " Court filing documents attached to SMS messages give every touch authority.", ""),
    ("casey-huff", " No PropStream, no vendor lists, just county data filtered", " The county data is filtered"),
    ("craig", "The pre-filtered PropStream pulls gave way to Duval County records", "He switched from bought lists to Duval County records"),
    ("david-preston", " The advice they give anyone starting now:", ""),
    ("david-preston", ' Six weeks later they let him go; "his willingness to learn was zero." A Philippines VA', " Six weeks later a Philippines VA"),
    ("david-preston", " They hired and fired six people in four months and kept dialing through all of it.", ""),
    ("david-preston", ", including a house bought for $2,500", ""),
    ("florida-sell-now", " Private investigators pick up the dead ends. The network now runs the other way too. Sheriff deputies and code enforcement officers send them properties nobody maintains. After the pair spoke at Florida's statewide code enforcement meetup, 15 to 20 officers stayed in contact.", ""),
    ("gerald-donaire", " Weekly deal flow is now repeatable instead of lucky.", ""),
    ("gerald-donaire", "He used to pay for a second skip trace location on every dead record. Then he checked the numbers inside the platform.", "He used to pay for a second skip trace on every dead record."),
    ("gerald-donaire", "Now the second location only runs", "Now the second one only runs"),
    ("jacob-bluestein", "The target for the year is", "His target for the year, not yet reached, is"),
    ("jamisha", " The seller's husband got sick and the sale went on the back burner.", " The timing wasn't right."),
    ("joaquin-rosario", " Her house had burnt down and been condemned, and she was facing $35,000 to knock it down.", ""),
    ("joaquin-rosario", " Multiply that discipline across 50,000 free records and you get the operation Tyler says is close to crossing the seven-figure mark.", ""),
    ("john-foreclosure-specialist", " Texas property taxes make a vacant house expensive fast, which is exactly the pressure he looks for.", ""),
    ("john-foreclosure-specialist", " Texas allows that document to bypass probate entirely, and the title company accepted it for clear title.", " The title company accepted it."),
    ("john-foreclosure-specialist", " Another wholesaler had the family at $75K and dragged their feet until the contract died. John quoted $55K, told", " An earlier contract with another buyer had fallen through. John quoted $55K, told"),
    ("john-foreclosure-specialist", " from leads other investors intentionally skipped", ""),
    ("jordan-rabb", "against his old PropStream pulls and found", "against his older lists and found"),
    ("jose-pena", "and his general contractor's license changes the first thirty seconds of every call", "and he opens the call as a licensed contractor who can help"),
    ("jose-pena", " He also makes selling painless: he serves tenant non-renewal notices himself and takes properties with tenants in place.", ""),
    ("jose-pena", " Hiring scared him.", ""),
    ("jose-pena", " One portfolio owner who refused to sell watched Jose raise rents on comparable houses, copied the playbook, then became one of his private lenders.", ""),
    ("josh-newman", "Instead of one blanket liens list from PropStream, he", "Instead of one blanket liens list, he"),
    ("josh-newman", " A retired couple in Destin owned a $650,000 Birmingham house their tenant had wrecked, with $500,000 still owed on it. Josh contracted it at $225,000, sold it to a buyer at $310,000, and the sellers brought over $277,000 to closing to be done with it. That was an $85,000 deal.", " Josh contracted it at $225,000 and sold it at $310,000, an $85,000 deal."),
    ("josh-newman", " His KPIs stay rough, tracked by hand in free Podio, and he says so.", ""),
    ("josh-newman", "Their second house added", "A second house added"),
    ("joshua", "tenant occupied, a senior owner with health issues.", "tenant occupied."),
    ("joshua", " He positions it the way a title company would, as a buyer under contract who needs the number to close.", ""),
    ("joshua", "Under the old model that lead was garbage, marked unresponsive and buried", "Under the old model that lead was marked unresponsive and buried"),
    ("justin-black", "cash reserves, clearing the credit card debt, and", "cash reserves and"),
    ("justin-black", " The seller first wanted $156,000, called back ready once his brother-in-law moved out, and signed", " The seller first wanted $156,000, called back later, and signed"),
    ("kevin-davis", "a quarterly rehash of ringless voicemail and hand-picked texts", "a quarterly rehash"),
    ("kevin-hernandez", " PropStream's List Automator formatted the raw file, Smarter Contact skip traced it, and it landed in the account in April.", " It landed in the account in April."),
    ("kevin-hernandez", "The churn and burn version of this business would have blasted that record once and moved on. The organized version closed it.", ""),
    ("mara-garcia", "the PropStream pulls, the county data, the old Podio pipeline, four years of dead leads. Podio is gone.", "bought lists, county data, her old pipeline, four years of dead leads."),
    ("mara-garcia", "cleaning the PropStream imports", "cleaning imports"),
    ("mara-garcia", " Her own estimate of the cost of waiting: with this system two years earlier, she believes she would be at three or four million.", ""),
    ("percy", " He asked the seller for a $50,000 reduction, passed $40,000 of it to the buyer, and kept the difference.", ""),
    ("percy", "Instead of dropping it and shrinking the fee, Percy", "Percy"),
    ("philip-jordan", "started as a vacant hoarder house three weeks", "started as a vacant house three weeks"),
    ("philip-jordan", "his two sisters, who had walked away from their childhood home", "his two sisters"),
    ("philip-jordan", "A year earlier he had no income, severe debt, and a start-stop habit. Now", "Now"),
    ("philip-jordan", "debt free by year end, systems", "systems"),
    ("quentin-jivery", ", and he quit the carpentry job. He is blunt about the alternative: spending what others claim is required would leave him broke, miserable, and back at the job.", "."),
    ("sam-oneil", " That is roughly a 37x monthly return on marketing dollars: $60K over an average $1,600 spend.", ""),
    ("steven-chatto", "The first big deal shows the style. A seller countered that his brother had a $100,000 buyer, so send $101,000. Steven signed it and sold the contract for $160,000. That is $160,000 minus $101,000, a $59,000 spread, from a property nobody could price. The deals where nobody knows what it is worth, he says, are where he makes the bigger spreads.", "His first big wholesale deal was signed at $101,000 and sold at $160,000, a $59,000 spread."),
    ("torin-murphin", "One of those Friday doors belonged to a widowed owner whose late husband held the phone records, which is why every number came back dead. Her auction date was March 8. She agreed to sell on the spot, and Torin assigned the contract the next day for $42,000. She nets an estimated $25,000 to $30,000 with extra time to move, and the buyer expects around $50,000 on the flip.", "One of those Friday doors led to a contract, and Torin assigned it for $42,000."),
]


class Page(HTMLParser):
    """Collects text as (tag, id path, text) pieces, plus links and videos."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, str, str]] = []
        self.blocks: list[dict] = []
        self.video = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "iframe":
            found = re.search(r"(?:embed%2F|embed/|youtu\.be/)([\w-]{11})", a.get("src") or a.get("data-src") or "")
            if found and not self.video:
                self.video = found[1]
        if tag not in VOID:
            self.stack.append((tag, a.get("id") or "", a.get("class") or ""))
        if tag in ("h1", "h2", "h3", "p", "li", "blockquote"):
            self.blocks.append(self._block(tag, a.get("class") or ""))

    def _block(self, tag, cls):
        return {"tag": tag, "class": cls, "text": "", "in": [s[1] for s in self.stack if s[1]]}

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if any(s[0] in ("script", "style", "noscript", "svg") for s in self.stack):
            return
        if not any(s[0] in ("h1", "h2", "h3", "p", "li", "blockquote") for s in self.stack):
            if data.strip():
                tag, _, cls = self.stack[-1] if self.stack else ("", "", "")
                self.blocks.append({**self._block(tag, cls), "text": data})
        elif self.blocks:
            self.blocks[-1]["text"] += data


def clean(text: str) -> str:
    text = text.replace("‍", "").replace("​", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def fetch(path: str, cache: Path | None) -> str:
    if cache:
        return (cache / f"{path.rsplit('/', 1)[-1]}.html").read_text(encoding="utf-8")
    time.sleep(0.7)
    request = urllib.request.Request(SITE + path, headers={"User-Agent": "Mozilla/5.0 (brain importer)"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return reply.read().decode("utf-8")


def read(html: str) -> dict:
    page = Page()
    page.feed(html)
    blocks = [{**b, "text": clean(b["text"])} for b in page.blocks]
    blocks = [b for b in blocks if b["text"]]
    start = next(i for i, b in enumerate(blocks) if "cs-hero-h1" in b["in"])
    story: dict = {"video": page.video, "name": blocks[start - 1]["text"], "hook": blocks[start]["text"], "summary": ""}
    end = next((i for i, b in enumerate(blocks) if b["text"] == "Before and After"), len(blocks))
    story["facts"] = {}
    # "Revenue" is left out: the website uses it for goals, deal counts and months too.
    for label in ("Market", "Niche", "Team size", "Monthly overhead", "Time to first deal"):
        at = next((i for i in range(start, end) if blocks[i]["text"] == label), None)
        if at and blocks[at + 1]["text"].lower() not in ("n/a", "not available", "-"):
            story["facts"][label] = blocks[at + 1]["text"]
    story["summary"] = blocks[start + 1]["text"]
    story["features"] = text_after(blocks[start:end], "Favorite features", "The Challenge")
    story["sections"] = {
        # Quotes stay on the website, so agents don't repeat someone's words as their own.
        title: [b for b in blocks if where in b["in"] and b["tag"] != "blockquote"]
        for title, where in (("What they did", "cs-rt-built"), ("What they reported", "cs-rt-results"))
    }
    return story


def text_after(blocks: list[dict], first: str, last: str) -> list[str]:
    texts = [b["text"] for b in blocks]
    if first not in texts:
        return []
    rest = texts[texts.index(first) + 1:]
    return rest[: rest.index(last)] if last in rest else rest[:1]


def render(slug: str, story: dict) -> str:
    facts = [f"- **{label}:** {value}" for label, value in story["facts"].items()]
    out = ["---", "type: case-studies", f"source: {SITE}/cases/user-case-studies/{slug}", "---", f"# {story['name']}: {story['hook']}", "",
           "Back to [[datasift/case-studies/all-stories]]. One person's results, as published on DataSift's website. They aren't typical or promised.", "",
           story["summary"], ""]
    out += facts + [""]
    if story["features"]:
        out += [f"**Favorite features:** {', '.join(story['features'])}", ""]
    for title, blocks in story["sections"].items():
        if not blocks:
            continue
        out += [f"## {title}", ""]
        for b in blocks:
            lead = {"h3": "### ", "li": "- "}.get(b["tag"], "")
            out += [lead + b["text"], ""]
    links = [f"[Full story]({SITE}/cases/user-case-studies/{slug})"]
    if story["video"]:
        links.append(f"[Watch](https://www.youtube.com/watch?v={story['video']})")
    out.append(" · ".join(links))
    text = "\n".join(out) + "\n"
    for page, wrong, right in FIXES:
        if page == slug:
            if wrong not in text:
                print(f"  fix no longer needed on {slug}: {wrong!r}")
            text = text.replace(wrong, right)
    return text


def listing(stories: dict[str, dict]) -> str:
    rows = ["| Who | Where | Headline | What they worked |", "|---|---|---|---|"]
    for slug, s in sorted(stories.items(), key=lambda kv: kv[1]["name"].lower()):
        cell = [f"{s['name']} [[datasift/case-studies/stories/{slug}]]", s["facts"].get("Market", ""), s["hook"], s["facts"].get("Niche", "")]
        rows.append("| " + " | ".join(c.replace("|", "/") for c in cell) + " |")
    return "\n".join(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="cache", type=Path, help="read saved pages from this folder instead of the website")
    cache = parser.parse_args().cache
    slugs = sorted(set(re.findall(r"/cases/user-case-studies/([a-z0-9-]+)\"", fetch(LIBRARY, cache))))
    if len(slugs) < 20:
        sys.exit(f"Only found {len(slugs)} stories. The website probably changed; nothing was written.")
    folder = OUT / "stories"
    folder.mkdir(parents=True, exist_ok=True)
    stories = {}
    for slug in slugs:
        if slug in SKIP:
            continue
        try:
            story = read(fetch(f"/cases/user-case-studies/{slug}", cache))
        except StopIteration:
            print(f"  could not read {slug}; left as it was")
            continue
        missing = [t for t, b in story["sections"].items() if not b]
        if missing:
            print(f"  {slug}: no {', '.join(missing)}")
        story["hook"] = HOOKS.get(slug, story["hook"])
        if not (folder / f"{slug}.md").exists():
            print(f"  new: {slug}. Read it before you commit it.")
        stories[slug] = story
        (folder / f"{slug}.md").write_text(render(slug, story), encoding="utf-8", newline="\n")
    for page in sorted(folder.glob("*.md")):
        if page.stem not in slugs:
            print(f"  no longer on the website: {page.name}. Check with the customer team, then remove it.")
    book = OUT / "all-stories.md"
    text = book.read_text(encoding="utf-8")
    book.write_text(text[: text.index(START)] + START + "\n" + listing(stories) + "\n" + text[text.index(END):], encoding="utf-8", newline="\n")
    print(f"{len(stories)} stories")


if __name__ == "__main__":
    main()
