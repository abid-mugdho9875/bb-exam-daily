#!/usr/bin/env python3
"""BB Exam Daily: a free daily study brief for the Bangladesh Bank exam.

Collects the latest editorials (The Daily Star) and banking/economy news
(The Financial Express, The Business Standard), asks Google's Gemini API to
write a study brief and saves it into the website folder docs/briefs/
(published with GitHub Pages). Telegram delivery is optional.

Uses only the Python standard library. Settings come from environment
variables (GitHub Actions secrets):
  GEMINI_API_KEY      required
  TELEGRAM_BOT_TOKEN  optional (with TELEGRAM_CHAT_ID: also send to Telegram)
  TELEGRAM_CHAT_ID    optional
  GEMINI_MODEL        optional, tried before the built-in list

Usage:
  python bbdaily.py                 normal daily run
  python bbdaily.py --test-telegram send a test message only
  python bbdaily.py --from-json F   send an existing brief file (no news, no AI)
  python bbdaily.py --index         rebuild docs/briefs/index.json only
"""

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

DHAKA = timezone(timedelta(hours=6))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
MODELS = ["gemini-3.5-flash", "gemini-2.5-flash", "gemini-3.1-flash-lite"]
SAVE_DIR = os.path.join("docs", "briefs")
TG_LIMIT = 3900  # Telegram allows 4096 characters per message

# FIX: time limits, so a slow or blocked news site can never make the whole
# GitHub job run past its time limit (a timed-out job saves nothing).
PAGE_TIMEOUT = 15          # seconds for one news page
COLLECT_BUDGET = 6 * 60    # seconds for all news collecting together
GEMINI_TIMEOUT = 120       # seconds for one Gemini call

# Where to look. Each source: listing page, regex a link must match, how many.
SOURCES = {
    "editorial": [
        ("The Daily Star", "https://www.thedailystar.net/opinion/editorial",
         r"thedailystar\.net/opinion/editorial/news/[a-z0-9-]+-\d+$", 3),
        ("The Daily Star", "https://www.thedailystar.net/opinion/views",
         r"thedailystar\.net/opinion/views/(?:[a-z0-9-]+/)?news/[a-z0-9-]+-\d+$", 2),
    ],
    "news": [
        ("The Financial Express", "https://thefinancialexpress.com.bd/",
         r"thefinancialexpress\.com\.bd/(?:economy|trade|bangladesh|stock)/(?:bangladesh/)?[a-z0-9-]{12,}$", 8),
        ("The Business Standard", "https://www.tbsnews.net/economy",
         r"tbsnews\.net/economy/(?:[a-z]+/)?[a-z0-9-]+-\d+$", 6),
        ("The Business Standard", "https://www.tbsnews.net/economy/banking",
         r"tbsnews\.net/economy/banking/[a-z0-9-]+-\d+$", 4),
    ],
}
# Used only if a site blocks direct access.
GNEWS = {
    "The Daily Star": "site:thedailystar.net editorial",
    "The Financial Express": "site:thefinancialexpress.com.bd economy OR banking",
    "The Business Standard": "site:tbsnews.net economy OR banking",
}
PRIORITY = ("bangladesh bank", "bb ", "policy rate", "inflation", "reserve", "remittance",
            "dollar", "exchange rate", "export", "import", "loan", "npl", "default",
            "bank", "budget", "revenue", "nbr", "imf", "world bank", "adb", "ldc",
            "gdp", "credit", "stock", "ipo", "bsec", "adp", "deposit", "interest")


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def fetch(url, data=None, headers=None, timeout=PAGE_TIMEOUT):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")


class PageParser(HTMLParser):
    """Collects links, paragraphs, the h1 and og:title from a page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.paras = [], []
        self.title, self._a, self._p, self._h1 = "", None, None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self._a = [a["href"], ""]
        elif tag == "p":
            self._p = ""
        elif tag == "h1":
            self._h1 = ""
        elif tag == "meta" and a.get("property") == "og:title" and not self.title:
            self.title = a.get("content", "")

    def handle_endtag(self, tag):
        if tag == "a" and self._a:
            self.links.append((self._a[0], " ".join(self._a[1].split())))
            self._a = None
        elif tag == "p" and self._p is not None:
            t = " ".join(self._p.split())
            if len(t) > 60:
                self.paras.append(t)
            self._p = None
        elif tag == "h1" and self._h1 is not None:
            if not self.title:
                self.title = " ".join(self._h1.split())
            self._h1 = None

    def handle_data(self, d):
        if self._a is not None:
            self._a[1] += d
        if self._p is not None:
            self._p += d
        if self._h1 is not None:
            self._h1 += d


def parse(page):
    p = PageParser()
    p.feed(page)
    return p


def list_links(base, page, pattern, limit):
    out, seen = [], set()
    for href, text in parse(page).links:
        url = urllib.parse.urljoin(base, href).split("#")[0].split("?")[0]
        if url in seen or not re.search(pattern, url):
            continue
        seen.add(url)
        out.append({"url": url, "title": text})
    return out[:limit * 3]  # extra, trimmed after ranking


def google_news(source):
    q = urllib.parse.quote(GNEWS[source] + " when:2d")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-BD&gl=BD&ceid=BD:en"
    items = []
    for it in ET.fromstring(fetch(url)).iter("item"):
        title = (it.findtext("title") or "").rsplit(" - ", 1)[0]
        items.append({"url": it.findtext("link") or "", "title": title,
                      "text": "", "source": source})
    return items[:8]


def article(item):
    try:
        p = parse(fetch(item["url"]))
        item["title"] = p.title or item["title"]
        item["text"] = " ".join(p.paras)[:3500]
    except Exception as e:  # keep the headline even if the page fails
        log("  article failed:", item["url"], e)
        item.setdefault("text", "")
    return item


def score(item):
    t = (item["title"] + " " + item["url"]).lower()
    return sum(k in t for k in PRIORITY)


RECENT_DAYS = 3  # skip articles already used in this many earlier briefs


def recent_urls(today, days=RECENT_DAYS):
    """URLs used in the last few saved briefs, so the same stories are not repeated."""
    used = set()
    try:
        names = sorted(f for f in os.listdir(SAVE_DIR)
                       if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", f) and f[:-5] < today)
    except FileNotFoundError:
        return used
    for f in names[-days:]:
        try:
            with open(os.path.join(SAVE_DIR, f), encoding="utf-8") as fh:
                b = json.load(fh)
        except Exception:
            continue
        for sec in ("editorials", "news"):
            used.update(it.get("url") for it in b.get(sec) or [] if it.get("url"))
    return used


def collect(today=None):
    found, notes = {"editorial": [], "news": []}, []
    used = recent_urls(today or datetime.now(DHAKA).strftime("%Y-%m-%d"))
    deadline = time.time() + COLLECT_BUDGET
    for kind, sources in SOURCES.items():
        for name, page_url, pattern, limit in sources:
            if time.time() > deadline:
                log(f"Time budget used up, skipping {page_url}")
                notes.append(f"{name} was partly skipped (slow sites)")
                continue
            log(f"Reading {page_url}")
            try:
                links = list_links(page_url, fetch(page_url), pattern, limit)
                if not links:
                    raise ValueError("no matching links (site layout may have changed)")
                fresh = [it for it in links if it["url"] not in used]
                if fresh:  # prefer stories not used in recent briefs
                    links = fresh
                else:
                    log("  only already-used stories found here")
                if kind == "news":
                    links.sort(key=score, reverse=True)
                for it in links[:limit]:
                    it["source"] = name
                    if time.time() > deadline:  # keep the headline, skip the page
                        it["text"] = ""
                        found[kind].append(it)
                        continue
                    found[kind].append(article(it))
                    time.sleep(1)
            except Exception as e:
                log(f"  failed: {e}; using Google News headlines")
                notes.append(f"{name} could not be read directly")
                try:
                    found[kind].extend(google_news(name)[:limit])
                except Exception as e2:
                    log("  Google News also failed:", e2)
    for kind in found:  # remove duplicates
        seen, uniq = set(), []
        for it in found[kind]:
            if it["url"] and it["url"] not in seen:
                seen.add(it["url"])
                uniq.append(it)
        found[kind] = uniq
    return found, sorted(set(notes))


PROMPT = """You prepare a daily study brief for a student in Bangladesh preparing for the
Bangladesh Bank job exam (Assistant Director / Officer, written and MCQ). The student
wants to improve written English (focus writing, essays, Bangla-English translation)
and to know important banking and economy news. Use simple, clear English.
Vocabulary is a big part of the exam (synonyms, antonyms, idioms, one-word
substitution, sentence completion), so the vocabulary part matters a lot.

Today is {date}. Below are today's articles. Use ONLY facts found in them. Never invent
numbers. Paraphrase in your own words; never copy sentences. Use the exact URLs given.

Return ONLY a JSON object with this shape:
{{
 "headline": "one sentence summing up the day's main economic story",
 "keyFigures": [{{"value": "7.97%", "label": "Inflation, November"}}],   (up to 5)
 "editorials": [{{"title": "", "url": "", "source": "", "summary": "3-4 sentences",
                  "examUse": "which essay/focus-writing topic it helps"}}],   (2-3, from EDITORIALS)
 "news": [{{"title": "", "url": "", "source": "", "summary": "2-3 sentences",
            "numbers": ["short key number with label"]}}],   (4-6, from NEWS; prefer Bangladesh Bank,
            monetary policy, inflation, reserves, exchange rate, remittance, trade, banking problems,
            budget and revenue, IMF/WB/ADB, LDC graduation, capital market, big projects)
 "vocab": [{{"term": "", "pos": "noun / verb / adjective / adverb", "meaning": "simple English",
             "bangla": "Bangla meaning in Bangla script",
             "synonyms": ["2-3"], "antonyms": ["1-2, or empty if none"],
             "example": "short example sentence of your own about today's news",
             "from": "title of the article the word appears in"}}],
     (exactly 10; words that really appear in today's articles; useful, exam-level words, not
      basic ones; most exam-useful first; do NOT use any word from RECENT WORDS)
 "idioms": [{{"phrase": "", "meaning": "simple English", "bangla": "Bangla meaning in Bangla script",
              "example": "short example sentence of your own"}}],
     (3 idioms or phrasal verbs often asked in Bangladesh job exams; tie the example to today's
      news if you can; do NOT repeat any from RECENT WORDS)
 "oneWord": [{{"clue": "a group of words, e.g. 'a person who lends money at very high interest'",
               "word": "usurer"}}],   (3 one-word substitutions, banking/economy themed if possible)
 "vocabQuiz": [{{"q": "question", "options": ["A", "B", "C", "D"], "answer": 0,
                 "explain": "one short line"}}],
     (6 MCQs in Bangladesh Bank exam style: synonym, antonym, fill in the blank, idiom meaning.
      4 about today's vocab/idioms and 2 about REVIEW WORDS (if any are given).
      "answer" is the 0-based index of the correct option. Vary the position of the answer.)
 "focus": {{"topic": "", "ideas": ["4-5 bullet ideas"], "openings": ["2 strong opening sentences"]}},
 "translations": [{{"bn": "Bangla sentence in Bangla script", "en": "model English translation"}}],   (3)
 "facts": ["5 one-line facts for MCQ"]
}}

RECENT WORDS (already taught, do not reuse):
{recent_words}

REVIEW WORDS (taught on earlier days, quiz 2 of them):
{review_words}

EDITORIALS:
{editorials}

NEWS:
{news}
"""


VOCAB_LOOKBACK = 14            # days of earlier words Gemini must not repeat
REVIEW_GAPS = (1, 3, 7)        # spaced review: words come back 1, 3 and 7 days later
REVIEW_PER_DAY = 3             # top words taken from each of those days


def load_brief(date):
    try:
        with open(os.path.join(SAVE_DIR, f"{date}.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def recent_terms(today, days=VOCAB_LOOKBACK):
    """Words and idioms taught in the last few days, so Gemini picks new ones."""
    d0 = datetime.strptime(today, "%Y-%m-%d")
    out = []
    for n in range(1, days + 1):
        b = load_brief((d0 - timedelta(days=n)).strftime("%Y-%m-%d")) or {}
        out += [v.get("term") for v in b.get("vocab") or [] if v.get("term")]
        out += [v.get("phrase") for v in b.get("idioms") or [] if v.get("phrase")]
    return list(dict.fromkeys(out))


def review_words(today):
    """Top words from the briefs 1, 3 and 7 days ago, for spaced review."""
    d0 = datetime.strptime(today, "%Y-%m-%d")
    out, seen = [], set()
    for gap in REVIEW_GAPS:
        day = (d0 - timedelta(days=gap)).strftime("%Y-%m-%d")
        b = load_brief(day) or {}
        for v in (b.get("vocab") or [])[:REVIEW_PER_DAY]:
            if v.get("term") and v["term"].lower() not in seen:
                seen.add(v["term"].lower())
                out.append({"term": v["term"], "meaning": v.get("meaning", ""),
                            "bangla": v.get("bangla", ""), "example": v.get("example", ""),
                            "date": day, "gap": gap})
    return out


def clean_vocab(brief):
    """Keep only well-formed vocabulary items and quiz questions."""
    brief["vocab"] = [v for v in brief.get("vocab") or [] if isinstance(v, dict) and v.get("term")]
    brief["idioms"] = [v for v in brief.get("idioms") or [] if isinstance(v, dict) and v.get("phrase")]
    brief["oneWord"] = [v for v in brief.get("oneWord") or []
                        if isinstance(v, dict) and v.get("clue") and v.get("word")]
    quiz = []
    for q in brief.get("vocabQuiz") or []:
        if not isinstance(q, dict):
            continue
        opts, ans = q.get("options"), q.get("answer")
        if (q.get("q") and isinstance(opts, list) and len(opts) >= 2
                and isinstance(ans, int) and 0 <= ans < len(opts)):
            quiz.append(q)
    brief["vocabQuiz"] = quiz
    return brief


def block(items):
    return "\n\n".join(
        f"[{i + 1}] {it['source']} | {it['title']}\nURL: {it['url']}\n"
        f"TEXT: {it['text'] or '(headline only)'}"
        for i, it in enumerate(items)) or "(none found)"


def gemini(prompt):
    key = os.environ["GEMINI_API_KEY"]
    models = [m for m in [os.environ.get("GEMINI_MODEL", "").strip()] + MODELS if m]
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
    }).encode()
    last = None
    for model in dict.fromkeys(models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(2):
            try:
                log(f"Asking Gemini ({model})")
                res = json.loads(fetch(url, data=body, timeout=GEMINI_TIMEOUT, headers={
                    "x-goog-api-key": key, "Content-Type": "application/json"}))
                text = "".join(p.get("text", "") for p in
                               res["candidates"][0]["content"]["parts"])
                text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
                return json.loads(text), model
            except urllib.error.HTTPError as e:
                last = f"{model}: HTTP {e.code} {e.read().decode('utf-8', 'replace')[:300]}"
                log("  " + last)
                if e.code in (429, 500, 503) and attempt == 0:
                    time.sleep(20)
                    continue
                break
            except Exception as e:
                last = f"{model}: {e}"
                log("  " + last)
                break
    raise RuntimeError(f"Gemini failed: {last}")


def clean(brief, known_urls):
    """Drop any link the AI did not get from us."""
    for sec in ("editorials", "news"):
        for it in brief.get(sec) or []:
            if it.get("url") not in known_urls:
                it["url"] = ""
    return brief


# ---------- Telegram ----------

def e(s):
    return html.escape(str(s or ""), quote=False)


def link(it):
    u = it.get("url") or ""
    return f'\n<a href="{html.escape(u)}">Read original</a>' if u.startswith("https://") else ""


def to_messages(b, date, notes):
    d = datetime.strptime(date, "%Y-%m-%d").strftime("%A, %d %B %Y")
    parts = [f"📘 <b>BB Exam Daily</b>\n{e(d)}\n\n<i>{e(b.get('headline'))}</i>"]
    figs = b.get("keyFigures") or []
    if figs:
        parts.append("\n".join(f"• <b>{e(f.get('value'))}</b>  {e(f.get('label'))}" for f in figs))

    parts.append("<b>1. Editorial notes</b>")
    for it in b.get("editorials") or []:
        parts.append(f"<b>{e(it.get('title'))}</b> ({e(it.get('source'))})\n{e(it.get('summary'))}\n"
                     f"✍️ <i>Exam use:</i> {e(it.get('examUse'))}{link(it)}")

    parts.append("<b>2. Banking &amp; economy news</b>")
    for it in b.get("news") or []:
        nums = "\n".join(f"🔢 {e(n)}" for n in it.get("numbers") or [])
        parts.append(f"<b>{e(it.get('title'))}</b> ({e(it.get('source'))})\n{e(it.get('summary'))}"
                     + (f"\n{nums}" if nums else "") + link(it))

    def word(v):
        head = f"<b>{e(v.get('term'))}</b>" + (f" <i>({e(v.get('pos'))})</i>" if v.get("pos") else "")
        extra = []
        if v.get("synonyms"):
            extra.append("Syn: " + e(", ".join(v["synonyms"])))
        if v.get("antonyms"):
            extra.append("Ant: " + e(", ".join(v["antonyms"])))
        return (f"{head}: {e(v.get('meaning'))}\n{e(v.get('bangla'))}"
                + (f"\n{' · '.join(extra)}" if extra else "")
                + f"\n<i>{e(v.get('example'))}</i>")

    parts.append("<b>3. Vocabulary</b>\n" + "\n\n".join(word(v) for v in b.get("vocab") or []))
    if b.get("idioms"):
        parts.append("<b>Idioms &amp; phrases</b>\n" + "\n\n".join(
            f"<b>{e(v.get('phrase'))}</b>: {e(v.get('meaning'))}\n{e(v.get('bangla'))}\n<i>{e(v.get('example'))}</i>"
            for v in b["idioms"]))
    if b.get("oneWord"):
        parts.append("<b>One-word substitution</b>\n" + "\n".join(
            f"• {e(v.get('clue'))}: <tg-spoiler>{e(v.get('word'))}</tg-spoiler>" for v in b["oneWord"]))
    if b.get("review"):
        parts.append("<b>Review: words from earlier days</b>\n" + "\n".join(
            f"• <b>{e(v.get('term'))}</b>: <tg-spoiler>{e(v.get('meaning'))} ({e(v.get('bangla'))})</tg-spoiler>"
            for v in b["review"]))
    quiz = b.get("vocabQuiz") or []
    if quiz:
        letters = "ABCDEFGH"
        parts.append("<b>Vocabulary quiz</b>\n" + "\n\n".join(
            f"{i + 1}. {e(q.get('q'))}\n"
            + "\n".join(f"   {letters[j]}) {e(o)}" for j, o in enumerate(q.get("options") or []))
            + f"\n<tg-spoiler>Answer: {letters[q['answer']]}. {e(q.get('explain'))}</tg-spoiler>"
            for i, q in enumerate(quiz)))

    f = b.get("focus") or {}
    parts.append(f"<b>4. Focus writing</b>\n<b>{e(f.get('topic'))}</b>\n"
                 + "\n".join(f"• {e(x)}" for x in f.get("ideas") or [])
                 + "\n\nModel openings:\n" + "\n".join(f"“{e(x)}”" for x in f.get("openings") or []))

    tr = b.get("translations") or []
    parts.append("<b>5. Translation practice</b>\nTranslate into English, then tap the hidden answer.\n\n"
                 + "\n\n".join(f"{i + 1}. {e(t.get('bn'))}\n<tg-spoiler>{e(t.get('en'))}</tg-spoiler>"
                               for i, t in enumerate(tr)))

    parts.append("<b>6. Quick facts for MCQ</b>\n" + "\n".join(
        f"{i + 1}. {e(x)}" for i, x in enumerate(b.get("facts") or [])))
    if notes:
        parts.append("<i>Note: " + e("; ".join(notes)) + ", so headlines only were used.</i>")

    msgs, cur = [], ""
    for p in parts:
        if len(p) > TG_LIMIT:  # a single huge part: cut it safely at a line end
            p = p[:TG_LIMIT].rsplit("\n", 1)[0]
        if cur and len(cur) + len(p) + 2 > TG_LIMIT:
            msgs.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        msgs.append(cur)
    return msgs


def telegram(text, parse_mode="HTML"):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    data = {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text,
            "disable_web_page_preview": "true"}
    if parse_mode:
        data["parse_mode"] = parse_mode
    try:
        fetch(f"https://api.telegram.org/bot{token}/sendMessage",
              data=urllib.parse.urlencode(data).encode())
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:300]
        if parse_mode:  # formatting problem: resend as plain text
            log("Telegram HTML failed, sending plain text:", detail)
            telegram(re.sub(r"<[^>]+>", "", html.unescape(text)), parse_mode=None)
        else:
            raise RuntimeError(f"Telegram failed: {detail}")


def telegram_on():
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def notify(text):
    """Send a warning to Telegram if it is set up; always print it."""
    log(text)
    if telegram_on():
        try:
            telegram(text, None)
        except Exception as err:
            log("  Telegram warning failed:", err)


def save(brief, date):
    os.makedirs(SAVE_DIR, exist_ok=True)
    with open(os.path.join(SAVE_DIR, f"{date}.json"), "w", encoding="utf-8") as fh:
        json.dump(brief, fh, ensure_ascii=False, indent=1)
    write_index()


def write_index():
    """docs/briefs/index.json: every saved date, newest first, for the website."""
    os.makedirs(SAVE_DIR, exist_ok=True)
    days = sorted((f[:-5] for f in os.listdir(SAVE_DIR)
                   if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", f)), reverse=True)
    entries = []
    for d in days:
        try:
            with open(os.path.join(SAVE_DIR, d + ".json"), encoding="utf-8") as fh:
                b = json.load(fh)
        except Exception:
            continue
        entries.append({"date": d, "headline": b.get("headline", "")})
    with open(os.path.join(SAVE_DIR, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(entries, fh, ensure_ascii=False, indent=1)


def send_all(msgs):
    for m in msgs:
        telegram(m)
        time.sleep(1)


def main():
    args = sys.argv[1:]
    date = datetime.now(DHAKA).strftime("%Y-%m-%d")
    if "--test-telegram" in args:
        telegram("✅ BB Exam Daily is connected. Your brief will arrive here every morning.")
        log("Test message sent.")
        return
    if "--index" in args:
        write_index()
        log("Rebuilt", os.path.join(SAVE_DIR, "index.json"))
        return
    if "--from-json" in args:
        path = args[args.index("--from-json") + 1]
        brief = json.load(open(path, encoding="utf-8"))
        send_all(to_messages(brief, brief.get("date", date), []))
        return

    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("Missing setting: GEMINI_API_KEY. Add it under Settings > Secrets and variables > Actions.")

    log(f"Making the brief for {date} (Dhaka date)")
    found, notes = collect(date)
    log(f"Found {len(found['editorial'])} opinion pieces and {len(found['news'])} news items")
    if not found["editorial"] and not found["news"]:
        notify("⚠️ BB Exam Daily: no news could be collected today. The newspaper sites "
               "may be down or may have changed. It will try again at the next backup time.")
        sys.exit(1)

    review = review_words(date)
    recent = recent_terms(date)
    prompt = PROMPT.format(
        date=date, editorials=block(found["editorial"]), news=block(found["news"]),
        recent_words=", ".join(recent) or "(none)",
        review_words="\n".join(f"- {r['term']}: {r['meaning']}" for r in review) or "(none)")
    try:
        brief, model = gemini(prompt)
    except Exception as err:
        heads = "\n".join(f"• {it['title']} ({it['source']})"
                          for it in (found["editorial"] + found["news"])[:12])
        notify(f"⚠️ BB Exam Daily: the AI step failed today ({err}).\n\nToday's headlines:\n{heads}")
        raise

    known = {it["url"] for k in found for it in found[k]}
    brief = clean_vocab(clean(brief, known))
    brief.update({"date": date, "model": model, "notes": notes, "review": review})
    save(brief, date)
    log(f"Saved {SAVE_DIR}/{date}.json")
    if telegram_on():
        try:  # FIX: a Telegram problem must not stop the brief being saved and published
            send_all(to_messages(brief, date, notes))
            log("Also sent to Telegram.")
        except Exception as err:
            log("Telegram failed, but the brief is saved:", err)


if __name__ == "__main__":
    main()
