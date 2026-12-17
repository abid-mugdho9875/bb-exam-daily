# BB Exam Daily

A free daily study brief for the Bangladesh Bank AD / Officer exam.
Every morning it reads The Daily Star, The Financial Express and The Business Standard,
asks Google Gemini to write a study brief, saves it, and publishes it on the website.
Every day's brief is kept, so you can open any earlier day from the date buttons.

Website: https://abid-mugdho9875.github.io/bb-exam-daily/

## Files

| File | What it does |
|---|---|
| `bbdaily.py` | Collects the news, asks Gemini, saves `docs/briefs/YYYY-MM-DD.json` and rebuilds `docs/briefs/index.json` |
| `.github/workflows/daily.yml` | Runs the script every morning (8:05 AM, with backups at 8:50 and 9:35 AM Dhaka time) and publishes the website |
| `docs/index.html` | The website |
| `docs/briefs/` | One file per day, plus `index.json` (the list of all days). Old days are never deleted |

## Vocabulary section

Each brief has a vocabulary part: 10 words taken from that day's articles (meaning, Bangla,
synonyms, antonyms, example), 3 idioms or phrases, 3 one-word substitutions, and a 6-question
quiz. Words come back for review 1, 3 and 7 days after they were taught, and words from the
last 14 days are not taught again. The settings are `VOCAB_LOOKBACK`, `REVIEW_GAPS` and
`REVIEW_PER_DAY` near the top of the prompt in `bbdaily.py`.

## Marker

On the website, select any text and tap green, yellow or red to mark it. Tap a mark to change
its colour or remove it (✕). Each day's marks are listed under "Your marks" at the bottom of
that day, where you can filter by colour. Marks are saved only in the browser on that device.

## Word meanings and My words

Double-tap (phone) or double-click (laptop) any English word in a brief to see its meaning in
a small popup. If the word was taught in a brief, its Bangla meaning from that brief is shown
first. The English meaning comes from the free Dictionary API (https://dictionaryapi.dev), and
there is a link to Google Translate for Bangla. Selecting a single word also shows a "Meaning"
button next to the marker colours. Tap "Save to My words" to keep a word; saved words are listed
under "My words" at the bottom of every day, where you can test yourself or remove them.
They are saved only in the browser on that device.

## One-time setup

1. **Secrets:** Settings > Secrets and variables > Actions > New repository secret
   - `GEMINI_API_KEY` (required, free from https://aistudio.google.com/apikey)
   - `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (optional, to also get the brief on Telegram)
2. **Pages:** Settings > Pages > Source: **GitHub Actions**
3. **Actions:** Settings > Actions > General > Allow all actions
4. Keep the workflow file on the **main** branch, in `.github/workflows/`.

## Daily use

Nothing to do. Open the website each morning.
To make a brief by hand: Actions > Daily BB Exam Brief > Run workflow.

## If a day is missing

Actions > Daily BB Exam Brief: open the run for that day.
- No run at all: GitHub skipped it; press Run workflow.
- Red X: open "Make today's brief" and read the error (usually the Gemini key or quota).
