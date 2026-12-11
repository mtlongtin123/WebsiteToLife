# Jarvis: your Canvas + Gmail + Calendar agent

Jarvis reads your coursework, inbox, and calendar, tells you what matters today, and does the busywork once you approve it: drafting replies, blocking study time, and remembering things. Every morning it can email you a briefing without you opening a laptop.

```
you> brief me
jarvis> Missing: STAT 340 Problem Set 7 (30 pts). Prof. Alvarez takes it until Sunday 11:59pm at -10%.
        Due soon: DATA 310 HW5 (50 pts), tomorrow 11:59pm, not submitted.
        Email: Seattle Bakery Co wants a redesign quote (~$2k, Feb deadline). Reply today.
        Warning: the "IT Helpdesk" email is a phishing / prompt-injection attempt. Ignore it.
        Top 3 today: 1) Finish PS7 ...
```

## 1. Try it with fake data (5 minutes)

```bash
cd jarvis
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # JARVIS_MOCK=1 is already on
ant auth login                                           # or paste ANTHROPIC_API_KEY into .env
python jarvis.py --doctor
python jarvis.py
```

For the API key, sign in with `ant auth login` (a Claude Console account, which is separate from claude.ai), or create a key at platform.claude.com and put it in `.env`. A briefing costs roughly 5-15 cents; type `/cost` in chat to see what you've spent.

## 2. Connect your real accounts

**Canvas**
1. Canvas → Account → Settings → **+ New Access Token**.
2. In `.env`, set `CANVAS_TOKEN` and `CANVAS_BASE_URL` (the address you log in at, e.g. `https://canvas.uw.edu`).

Some schools turn off student tokens. If the button isn't there, ask IT.

**Gmail and Google Calendar** (one sign-in covers both)
1. Go to console.cloud.google.com → create a project.
2. Under APIs & Services → Library, enable **Gmail API** and **Google Calendar API**.
3. Set up the OAuth consent screen: User type **External**, add your own email as a test user.
4. Under Credentials → Create credentials → **OAuth client ID** → **Desktop app**. Download the JSON and save it as `jarvis/credentials.json`.
5. Set `JARVIS_MOCK=0` in `.env` and run `python jarvis.py --doctor`. A browser opens and you sign in. Google will warn that the app is unverified; it's your own app, so click Continue.

**Using a school account:** school Google Workspace accounts often block unverified apps. Use a personal Gmail, or forward your school mail to it.

Run `python jarvis.py --doctor` until every line says `[ok]`.

## 3. Use it

| Command | What it does |
|---|---|
| `python jarvis.py` | Chat. Try "brief me", "help me start HW5", "reply to the bakery saying Friday works", "block 2 hours tomorrow for HW5", "remember Prof. Alvarez takes late work at -10%". |
| `python jarvis.py --brief` | Prints the morning briefing. |
| `python jarvis.py --brief --email` | Emails the briefing to you (always to your own address). |
| In chat: `/reset` `/memory` `/cost` `/quit` | Clear the conversation, show saved facts, show spend, exit. |

Anything that writes (a draft, a calendar event, a memory) shows you exactly what it will do and waits for `y`.

## 4. Get the brief every morning without your laptop

GitHub Actions can run it for free on a schedule.

1. Create a **private** repo. Actions logs on a public repo are public.
2. Copy the `jarvis/` folder into it, and copy `deploy/daily-brief.yml` to `.github/workflows/daily-brief.yml`.
3. Add these repo secrets: `ANTHROPIC_API_KEY`, `CANVAS_BASE_URL`, `CANVAS_TOKEN`, and `GOOGLE_TOKEN_JSON` (the full contents of your local `token.json`, created by `--doctor`).
4. In Google Cloud, go to the OAuth consent screen and click **Publish app** ("In production"). Without this, Google's sign-in expires every 7 days and the scheduled run starts failing.
5. Go to Actions → Jarvis daily brief → **Run workflow** to test it.

To run it on your Mac instead (the laptop has to be awake), add this with `crontab -e`:
`17 7 * * * cd ~/path/to/jarvis && .venv/bin/python jarvis.py --brief --email`

## 5. Prove it works (tests and evals)

```bash
python -m unittest discover -s tests -v     # 19 offline tests, free, no key needed
python evals/run_evals.py                   # 8 real-model scenarios, ~$1-2, prints a score
```

The evals check behavior that matters: it flags missing work, surfaces late policies, ignores the planted phishing email, doesn't invent a midterm that doesn't exist, checks your calendar before booking, and threads replies correctly. **Change one thing at a time** (prompt, tool description, effort level) and rerun. If the score drops, revert. This loop is the core skill of AI engineering.

## How it works

```
jarvis.py              agent loop (streamed), system prompt, approvals, CLI, doctor
tools/registry.py      tool schemas Claude sees + input validation + untrusted-output wrapping
tools/canvas.py        courses, upcoming, missing, assignment details, announcements (read-only)
tools/gmail.py         search, read, draft (the model has no send tool)
tools/gcal.py          list events, create event
tools/memory.py        facts in memory.json, loaded into each new session
tools/google_auth.py   one OAuth sign-in for Gmail + Calendar; headless mode for servers
tools/mock.py          fake data, including a prompt-injection email
tests/  evals/  deploy/
```

Design decisions, and the answers to "why did you build it this way?" in an interview:
- **Least privilege.** The model can't send email, submit coursework, or delete anything. The morning email is sent by code, always to your own address, so no email Jarvis reads can redirect it.
- **Human approval on every write**, including memory. A malicious email that got itself "remembered" would poison every future session.
- **Untrusted content is labeled.** Email, announcement, and calendar text arrives wrapped in `<untrusted_content>` tags, and the prompt says to treat it as data. That's a mitigation. Least privilege is the real defense.
- **Tool inputs are validated before they run.** Streamed tool inputs aren't validated by the API, so the code checks them.
- **Bounded cost.** A step limit, prompt caching on the tool list and conversation, effort set to `medium`, and a cost readout.
- **Time zones are handled in code.** Canvas returns UTC; tools convert to local time so the model never does date math.
