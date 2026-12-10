"""Rebuild the help-center half of brain/datasift/features/ from DataSift's public help center.

Each feature folder holds an index.md written by hand, and one page per help article written by
this script. Run it when the help center changes:

    python scripts/update_help_center.py                 # download (one page a second), then write
    python scripts/update_help_center.py --from some/dir # use pages already downloaded

It never edits the hand-written part of an index.md, only the article list at the bottom.
Standard library only.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import tempfile
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "brain" / "datasift" / "features"
SITEMAP = "https://intercom.help/reisift/sitemap.xml"
START, END = "<!-- help articles: written by scripts/update_help_center.py -->", "<!-- end help articles -->"

# Article number -> feature folder. An article that isn't here is reported, never guessed.
FEATURES: dict[str, str] = {
    "getting-started": "14646968 18303135 11321896 11115513 6749565 6502554 10984775",
    "account-and-team": "7104098 6198243 9903778 5992491 5277824 7000557",
    "credits-and-usage": "17603450 4637023",
    "dashboard-and-activity": "13251458 7104079 6350615",
    "siftmap": "9519141 12922078 14303306 15282418 14111831 10330865 11380514",
    "market-research": "12159411 12164037 13573592",
    "ai-scores": "13772087 18546724",
    "records": (
        "9462977 10744329 6476450 6500129 4637027 6329569 4857271 15465083 5118395 4879180 "
        "16150838 4998415"
    ),
    "filters-and-views": (
        "6209588 5942095 6272747 7239707 5201803 7960474 4364638 6330046 8298580 5097673 6620232 "
        "7733998 6500062 17072459 12696639 9675521"
    ),
    "property-page": "9376976 6808985 6342946 6216664 6449998 6226781 6390525 6342964 11849803 12677373",
    "owners-and-phonebook": "6559207 5530134 6516091 11328777 17718800 16151804 6991277 6974613",
    "lists-and-tags": "16948903 11385774 11386238 5544794 8194451 4364644 5544824 8194911 6445786 6384053 5520601",
    "statuses": "6167825 6418251 13222656",
    "uploads": (
        "6110158 5192915 8121323 5757563 5163033 5163000 5162996 5163030 5163025 5163018 6145784 "
        "8940693 6967520 9664131 8891915 15024419 10324565"
    ),
    "skip-tracing": "4637016 4800236 7150787",
    "marketing": (
        "10386670 12304442 12557390 10035633 10324372 8381230 9689410 9692952"
    ),
    "direct-mail": "9953856 10014143 8956050",
    "drip-campaigns": "12677375",
    "siftline": "6617238 6621230 6637055 6640844 12704143",
    "tasks-and-appointments": "6750231 5831958 13244225 13223117",
    "sequences": "6027453 6720616 7545323 7156704 7231936 6657200 6675800 12704224",
    "open-api": "16007533 16223626",
    "integrations": (
        "8130187 10065255 8127456 7026270 8117593 5448830 5437073 9505074 8864305 5760644 10492539 "
        "8863485 8881995 8863976 7047217 9518658"
    ),
}

# Inside Zapier the app is still called REISift, so those steps keep the old name.
KEEP_OLD_NAME = {"8117593", "5448830", "5437073", "9505074"}

# What has changed in the product since the article was written.
NOTES: dict[str, str] = {
    "18303135": "The AI Operator Bootcamp teaches different timing for a few follow-ups, such as rejected offers and ghosting leads. Use [[datasift/lead-management]] and [[datasift/acquisitions]].",
    "6620232": "New accounts come with the Default Build preset folders, which do this job. Start there. See [[datasift/features/getting-started/index]].",
    "4364638": "System lists now stack too, so filter by system list and custom list count. See [[datasift/features/lists-and-tags/index]].",
    "4364644": "DataSift now keeps system lists up to date for you. Make custom lists for data that isn't already a system list.",
    "5162996": "Upload limits are now property usage: [[datasift/features/credits-and-usage/index]].",
    "4637027": "Upload limits are now property usage: [[datasift/features/credits-and-usage/index]].",
    "5163000": "DataSift fills in many property details by itself on upload, so you may not need to map every column shown.",
    "8121323": "DataSift fills in many property details by itself on upload, so you may not need every column shown.",
    "6967520": "Records can now hold every owner on the deed. See Multiple Owners in [[datasift/features/owners-and-phonebook/index]].",
    "6516091": "You can now update, swap and merge owners in the app. See [[datasift/features/owners-and-phonebook/index]].",
    "6449998": "Records can now hold every owner on the deed. See [[datasift/features/owners-and-phonebook/index]].",
    "6145784": "You can also swap an owner inside the app, without an upload. See [[datasift/features/owners-and-phonebook/index]].",
    "5118395": "You can now fix an owner inside the app, without an upload. See [[datasift/features/owners-and-phonebook/index]].",
    "7156704": "The newer article is How To: Update and Manage Your Recently Sold Records, in [[datasift/features/siftmap/index]].",
    "6500062": "Tasks and presets now live under Events. See [[datasift/features/tasks-and-appointments/index]].",
    "6750231": "Tasks and presets now live under Events. See [[datasift/features/tasks-and-appointments/index]].",
    "5831958": "Tasks and presets now live under Events. See [[datasift/features/tasks-and-appointments/index]].",
    "9689410": "Tasks and presets now live under Events. See [[datasift/features/tasks-and-appointments/index]].",
    "9675521": "New accounts come with lead management presets already built. Use those first.",
    "6657200": "New accounts already have the New Lead status and a sequence that does this. Check there before building one.",
    "6675800": "The Default Build moves the card from one board to the next, so there is one live card per deal. Start with that.",
    "9692952": "New accounts already have the Return Mail tag.",
    "6418251": "The status list in a new account is in Ready on Day One, in [[datasift/features/getting-started/index]].",
    "10324372": "The fuller version is Creating Marketing Filters: Direct Mail, in this folder.",
    "14111831": "The fuller version is Lists: Custom & System Generated Lists, in [[datasift/features/lists-and-tags/index]].",
    "6330046": "How often vacancy is refreshed has changed since this was written. Trust what the app shows.",
    "12696639": "A starred quick filter shows for everyone who can see its folder.",
}

# Small corrections to the published wording.
FIXES: dict[str, list[tuple[str, str]]] = {
    "17603450": [(" You could link the Auto Update article here.", "")],
    "9953856": [("You can create ANY design you like including this awesome Taylor Swift postcard. 💖", "")],
}


class _Markdown(HTMLParser):
    """Enough of HTML to Markdown for a help article: headings, lists, tables, links, bold."""

    SKIP = {"script", "style", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.lists: list[list] = []
        self.hrefs: list[tuple[str, int]] = []
        self.bold_at: list[int] = []
        self.row: list[str] | None = None
        self.cell_at = 0
        self.rows = 0
        self.skip = 0

    def _break(self, count: int = 1) -> None:
        if self.row is not None:
            self.out.append(" ")
            return
        if self.lists and count > 1:
            count = 1
        self.out.append("\n" * count)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        attr = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self._break(2)
            self.out.append("## " if tag in ("h1", "h2") else "### ")
        elif tag in ("p", "div", "details"):
            if not self._bullet_open():
                self._break(2 if tag == "p" else 1)
        elif tag == "summary":
            self._break(2)
            self.out.append("### ")
        elif tag == "br":
            self._break()
        elif tag in ("ul", "ol"):
            self.lists.append([tag, 0])
        elif tag == "li" and self.lists:
            self.lists[-1][1] += 1
            kind, number = self.lists[-1]
            mark = f"{number}. " if kind == "ol" else "- "
            self.out.append("\n" + "  " * (len(self.lists) - 1) + mark)
        elif tag == "a":
            self.hrefs.append((attr.get("href") or "", len(self.out)))
        elif tag in ("b", "strong"):
            self.bold_at.append(len(self.out))
        elif tag == "table":
            self.rows = 0
            self._break(2)
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.cell_at = len(self.out)
        elif tag == "iframe":
            src = (attr.get("src") or "").replace("loom.com/embed/", "loom.com/share/")
            src = re.sub(r"youtube\.com/embed/([\w-]+).*", r"youtube.com/watch?v=\1", src)
            if src.startswith("http"):
                self._break(2)
                self.out.append(f"[Watch the video]({src.split('?sid')[0]})")
                self._break(2)

    def _bullet_open(self) -> bool:
        tail = "".join(self.out[-6:]).rstrip(" ")
        return bool(self.lists) and bool(re.search(r"(^|\n)\s*(-|\d+\.)$", tail))

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif re.fullmatch(r"h[1-6]", tag) or tag == "summary":
            self._break(2)
        elif tag == "p":
            self._break(2)
        elif tag in ("ul", "ol"):
            if self.lists:
                self.lists.pop()
            self._break(1 if self.lists else 2)
        elif tag == "a" and self.hrefs:
            href, at = self.hrefs.pop()
            text = re.sub(r"\s+", " ", "".join(self.out[at:])).strip()
            del self.out[at:]
            if re.search(r"\w", text) and href.startswith("http") and "intercomcdn" not in href:
                self.out.append(f"[{text}]({href})")
            elif text:
                self.out.append(text)
        elif tag in ("b", "strong") and self.bold_at:
            at = self.bold_at.pop()
            text = "".join(self.out[at:])
            if re.search(r"\w", text) and "\n" not in text.strip():
                lead = text[: len(text) - len(text.lstrip())]
                trail = text[len(text.rstrip()):]
                self.out[at:] = [f"{lead}**{text.strip()}**{trail}"]
        elif tag in ("td", "th") and self.row is not None:
            cell = re.sub(r"\s+", " ", "".join(self.out[self.cell_at:])).strip()
            del self.out[self.cell_at:]
            self.row.append(cell.replace("|", "/"))
        elif tag == "tr" and self.row is not None:
            cells, self.row = self.row, None
            self.out.append("\n| " + " | ".join(cells) + " |")
            if self.rows == 0:
                self.out.append("\n|" + "---|" * len(cells))
            self.rows += 1
        elif tag == "table":
            self._break(2)

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(re.sub(r"[\s​‍﻿]+", " ", data))

    def text(self) -> str:
        text = "".join(self.out).replace("\xa0", " ")
        lines = []
        for line in text.split("\n"):
            bare = line.strip()
            if bare in ("-", "**", "****", "##", "###", "## ", ":"):
                continue
            if bare.startswith("#"):
                bare = "#" * (len(bare) - len(bare.lstrip("#"))) + " " + bare.lstrip("# ").replace("**", "")
                if not re.search(r"\w", bare):
                    continue
                lines.append(bare)
                continue
            indent = re.match(r" *(?=(-|\d+\.) )", line)
            lines.append((indent.group(0) if indent else "") + re.sub(r" {2,}", " ", bare))
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        # No blank line between one bullet and the next.
        return re.sub(r"(?m)(^ *(?:-|\d+\.) .*)\n\n(?= *(?:-|\d+\.) )", r"\1\n", text)


def rename(text: str) -> str:
    """The product's old name, in prose only. Web addresses and the in-app preset folder keep it."""
    parts = re.split(r"(\]\([^)]*\)|https?://\S+|\S+@\S+|REISift Base Presets)", text)
    return "".join(p if i % 2 else re.sub(r"\b(REISift|Reisift|REISIFT|REI Sift)\b", "DataSift", p)
                   for i, p in enumerate(parts))


def download(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)

    def get(url: str) -> bytes:
        return urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30
        ).read()

    sitemap = get(SITEMAP).decode("utf-8")
    for url in re.findall(r"<loc>([^<]*/en/articles/[^<]*)", sitemap):
        target = folder / f"a_{url.rsplit('/', 1)[1]}.html"
        target.write_bytes(get(url))
        time.sleep(1)


def read_article(path: Path) -> dict | None:
    page = path.read_text(encoding="utf-8")
    data = re.search(r'__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    body = re.search(r"<article.*?</article>", page, re.S)
    content = json.loads(data.group(1))["props"]["pageProps"].get("articleContent") if data else None
    if not content or not body:
        return None
    number, slug = path.stem[2:].split("-", 1)
    parser = _Markdown()
    parser.feed(body.group(0))
    text, title = parser.text(), html.unescape(content["title"]).strip()
    if number not in KEEP_OLD_NAME:
        text, title = rename(text), rename(title)
    for old, new in FIXES.get(number, []):
        text = text.replace(old, new)
    return {
        "number": number,
        "slug": re.sub(r"-+", "-", slug.replace("reisift", "datasift")).strip("-")[:70].rstrip("-"),
        "title": title,
        "updated": content["lastUpdatedDate"][:10],
        "url": f"https://intercom.help/reisift/en/articles/{number}-{slug}",
        "text": text,
    }


def write(articles: list[dict]) -> list[str]:
    home = {number: feature for feature, ids in FEATURES.items() for number in ids.split()}
    problems = [f"no feature for article {a['number']}: {a['title']}" for a in articles if a["number"] not in home]
    have = {a["number"] for a in articles}
    problems += [f"article {n} is no longer in the help center ({home[n]})" for n in home if n not in have]
    for feature, ids in FEATURES.items():
        folder = ROOT / feature
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.md"):
            if old.name != "index.md":
                old.unlink()
        mine = sorted((a for a in articles if home.get(a["number"]) == feature),
                      key=lambda a: ids.split().index(a["number"]))
        for a in mine:
            note = NOTES.get(a["number"])
            (folder / f"{a['slug']}.md").write_text(
                f"---\ntype: help-article\nfeature: {feature}\nupdated: {a['updated']}\nsource: {a['url']}\n---\n"
                f"# {a['title']}\n\n"
                f"DataSift help article, last updated {a['updated']}. [Read it online with pictures]({a['url']}). "
                f"If a screen looks different from a step here, trust the screen.\n\n"
                + (f"**What's changed since:** {note}\n\n" if note else "")
                + a["text"] + "\n",
                encoding="utf-8", newline="\n",
            )
        listing = "\n".join([START, "## Help articles", ""]
                            + [f"- [[datasift/features/{feature}/{a['slug']}|{a['title']}]]" for a in mine] + [END])
        index = folder / "index.md"
        page = index.read_text(encoding="utf-8") if index.exists() else f"# {feature}\n\n{START}{END}\n"
        before, _, rest = page.partition(START)
        after = rest.partition(END)[2]
        index.write_text(before.rstrip() + "\n\n" + listing + (after or "\n"), encoding="utf-8", newline="\n")
    return problems


def main() -> int:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--from", dest="folder", help="folder of pages already downloaded")
    chosen = args.parse_args()
    folder = Path(chosen.folder) if chosen.folder else Path(tempfile.mkdtemp())
    if not chosen.folder:
        download(folder)
    articles = [a for a in map(read_article, sorted(folder.glob("a_*.html"))) if a]
    if not articles:
        print("No articles found. Nothing was changed.")
        return 1
    problems = write(articles)
    print(f"{len(articles)} articles in {len(FEATURES)} features")
    for line in problems:
        print("CHECK:", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
