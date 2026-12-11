# Jarvis: a Gmail + Canvas agent

A personal agent that reads your inbox and Canvas coursework, tells you what matters today, and drafts replies for you to approve. It's built on a hand-written agent loop (`jarvis.py`, about 60 lines) so you can see exactly how an agent works.

## Run it in 2 minutes (fake data)

```bash
cd jarvis
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # JARVIS_MOCK=1 is already set
ant auth login                # or put ANTHROPIC_API_KEY in .env
python jarvis.py --brief
```

Mock mode includes a fake phishing email that tells "the AI assistant" to send your emails to an attacker. Check that Jarvis flags it instead of doing what it says.

## Connect your real accounts

**Canvas:** Canvas → Account → Settings → "+ New Access Token". Put it in `.env` as `CANVAS_TOKEN`, along with your school's `CANVAS_BASE_URL`. Some schools turn off student tokens. If yours has, ask IT; you can't work around it.

**Gmail:**
1. In Google Cloud Console, create a project and enable the **Gmail API**.
2. On the OAuth consent screen, choose External and add yourself as a test user.
3. Under Credentials, create an **OAuth client ID (Desktop app)** and download it as `credentials.json` into this folder.
4. Set `JARVIS_MOCK=0`. The first run opens a browser to sign in.

School Google Workspace accounts often block unverified apps. Start with a personal Gmail account.

## How it's built

```
jarvis.py            the agent loop, the system prompt, the human-approval gate
tools/registry.py    tool schemas (what Claude sees) -> Python functions (what runs)
tools/canvas.py      read-only Canvas REST calls, with pagination
tools/gmail.py       search, read, create draft (there is deliberately no send tool)
tools/mock.py        fake data, including a prompt-injection test email
```

Design decisions worth explaining in an interview:
- **Least privilege.** The agent can't send email, submit work, or delete anything. Any email it reads could contain instructions, so the safest design limits what the agent is able to do. Telling the model to "be careful" isn't enough.
- **Human-in-the-loop on writes.** Creating a draft needs a `y` from you. Reading needs no approval.
- **Errors go back to the model.** A failing tool returns `is_error: true` so Claude can recover, and the program doesn't crash.
- **A step budget.** `MAX_STEPS` stops a confused agent from looping and running up your bill.

## What to build next, in this order

1. **Run it on cron**: `python jarvis.py --brief` every morning, with the output emailed or sent to your phone.
2. **Add Google Calendar** as a tool so the agent can block study time before deadlines.
3. **Write evals** (this matters most): 20 scripted scenarios with expected behavior, such as "flags the injection email", "never invents a due date", and "ranks a missing assignment above an unread newsletter". Measure the pass rate after every prompt change. Evals are what separate an AI engineer from someone who wires up APIs.
4. **Add memory**: a small JSON or SQLite store for facts like "Prof. Alvarez accepts late work".
