# BB Exam Daily: deployment guide

Website: https://abid-mugdho9875.github.io/bb-exam-daily/
Repository: https://github.com/abid-mugdho9875/bb-exam-daily

Everything is done in the browser on github.com. No software to install.

---

## Step 1: Upload the files

1. Unzip `bb-exam-daily.zip` on your computer.
2. Open your repository on GitHub.
3. Click **Add file > Upload files**.
4. Open the unzipped `bb-exam-daily` folder and drag **everything inside it** into the upload box:
   - `bbdaily.py`
   - `README.md` and `DEPLOY.md`
   - the `docs` folder (contains `index.html` and `briefs/`)
5. At the bottom, choose **Commit directly to the main branch** and click **Commit changes**.

Uploading replaces files with the same name. It never deletes your other brief files.

## Step 2: Update the workflow file

The `.github` folder is hidden on many computers and often does not upload by drag and drop, so do this by hand:

1. In your repository, open the folder **.github > workflows** and click your workflow file
   (for example `daily.yml`).
2. Click the **pencil icon** (Edit).
3. Select all the text and delete it.
4. Open `.github/workflows/daily.yml` from the zip in Notepad, copy all of it, and paste it in.
5. Click **Commit changes**.

If the `.github/workflows` folder does not exist: click **Add file > Create new file**, type the name
`.github/workflows/daily.yml`, paste the contents, and commit.

## Step 3: One-time settings (check each once)

**a) Gemini key**
Settings > Secrets and variables > Actions > **Secrets** tab.
There must be a secret named `GEMINI_API_KEY`.
If not: click **New repository secret**, name `GEMINI_API_KEY`, paste your key from
https://aistudio.google.com/apikey and save.

Optional, for Telegram: secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
Optional: a **Variable** (Variables tab) `GEMINI_MODEL` to choose the model first tried.

**b) GitHub Pages**
Settings > Pages > Build and deployment > Source: **GitHub Actions**.

**c) Actions allowed**
Settings > Actions > General > Actions permissions: **Allow all actions and reusable workflows**.
Same page, Workflow permissions: **Read and write permissions**, then Save.

## Step 4: Test it now

1. Click the **Actions** tab.
2. On the left, click **Daily BB Exam Brief**.
   If you see a yellow banner or an **Enable workflow** button, click it.
3. Click **Run workflow > Run workflow** (branch: main).
4. Wait 3 to 6 minutes. Both jobs, **brief** and **website**, should show a green tick.
5. Open the website and reload. Today's brief appears first; older days stay under the
   month selector and date buttons.

## Daily schedule

The brief is made automatically every morning, Dhaka time:

| Try | Dhaka time | Notes |
|---|---|---|
| 1 | 08:17 AM | main run |
| 2 | 08:47 AM | backup, skipped if today's brief already exists |
| 3 | 09:23 AM | backup, skipped if today's brief already exists |

GitHub can start scheduled runs 10 to 30 minutes late, so the brief normally appears
between 8 and 10 AM. You do not need to do anything.

To change the times, edit the `cron` lines in `.github/workflows/daily.yml`.
Cron uses UTC time: **Dhaka time minus 6 hours**. Example: 8:17 AM Dhaka = `"17 2 * * *"`.

## If something goes wrong

Open **Actions > Daily BB Exam Brief** and click the run for that day.

| What you see | What it means | What to do |
|---|---|---|
| No run that day | GitHub skipped the schedule | Click **Run workflow** |
| Red X on "Make today's brief", message about GEMINI_API_KEY | Key missing | Step 3a |
| Red X, "HTTP 429" or "quota" | Gemini free limit reached | Run again later, or the next day |
| Red X, "HTTP 400/403" from Gemini | Key wrong or expired | Make a new key, update the secret |
| Red X on "website" job | Pages not set up | Step 3b |
| Red X on "Save the brief", "permission denied" | Write access off | Step 3c, Workflow permissions |
| Yellow banner "scheduled workflows disabled" | Repo inactive 60 days | Click **Enable workflow** |
| Website says "list of briefs could not be loaded" | `docs/briefs/index.json` missing or broken | Run the workflow once; it rebuilds the list |

## Storage

Each day is saved as its own file in `docs/briefs/` (for example `2026-12-08.json`) and listed in
`docs/briefs/index.json`. Nothing is ever deleted. A full year is about 6 MB, far below GitHub's limit.
When uploading by hand, never delete another day's `.json` file.
