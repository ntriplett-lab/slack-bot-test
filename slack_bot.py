"""
Slack knowledge bot: automatically discovers and reads EVERY .md file
in a GitHub repo, then answers questions about them using the Claude API.

Runs in Socket Mode = no server or public URL needed locally; on Railway
it runs 24/7 as a worker.

Environment variables:
  SLACK_BOT_TOKEN   - starts with xoxb-
  SLACK_APP_TOKEN   - starts with xapp-
  ANTHROPIC_API_KEY - starts with sk-ant-
  GITHUB_RAW_URL    - EITHER a raw file URL (old style, still works)
                      OR just the repo URL, e.g.
                      https://github.com/ntriplett-lab/slack-bot-test
                      Only the owner/repo/branch parts are used; the bot
                      finds every .md file in the repo by itself.
Optional (needed for private repos):
  GITHUB_TOKEN      - a fine-grained personal access token with
                      Contents: Read-only on the repo

All GitHub fetching goes through api.github.com (not
raw.githubusercontent.com), which authenticates fine-grained tokens
correctly for private repos.
"""

import os
import requests
from urllib.parse import urlparse
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from anthropic import Anthropic

SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_APP_TOKEN = os.environ["SLACK_APP_TOKEN"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
GITHUB_REPO_URL = os.environ["GITHUB_RAW_URL"]
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")

# Files/folders to skip: these are Claude Code configuration, not
# sales knowledge. Add more names here anytime.
EXCLUDE_FILES = {"CLAUDE.md", "README.md"}
EXCLUDE_DIRS = (".claude/",)

app = App(token=SLACK_BOT_TOKEN)
claude = Anthropic(api_key=ANTHROPIC_API_KEY)


def _parse_repo_info(url: str):
    """
    Work out (owner, repo, branch) from either URL style:
      https://raw.githubusercontent.com/OWNER/REPO/BRANCH/path/file.md
      https://github.com/OWNER/REPO
      https://github.com/OWNER/REPO/tree/BRANCH
    """
    parsed = urlparse(url)
    parts = parsed.path.strip("/").split("/")
    owner, repo = parts[0], parts[1]
    branch = "main"
    if parsed.netloc == "raw.githubusercontent.com" and len(parts) >= 3:
        branch = parts[2]
    elif len(parts) >= 4 and parts[2] in ("tree", "blob"):
        branch = parts[3]
    return owner, repo, branch


def _gh_headers(raw: bool = False) -> dict:
    headers = {
        "Accept": "application/vnd.github.raw+json" if raw
        else "application/vnd.github+json"
    }
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return headers


def list_knowledge_files():
    """Return (owner, repo, branch, [paths]) for every .md in the repo."""
    owner, repo, branch = _parse_repo_info(GITHUB_REPO_URL)
    url = f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}"
    resp = requests.get(
        url, headers=_gh_headers(), params={"recursive": "1"}, timeout=15
    )
    resp.raise_for_status()

    paths = []
    for item in resp.json().get("tree", []):
        path = item.get("path", "")
        if item.get("type") != "blob" or not path.endswith(".md"):
            continue
        filename = path.split("/")[-1]
        if filename in EXCLUDE_FILES:
            continue
        if any(path.startswith(d) for d in EXCLUDE_DIRS):
            continue
        paths.append(path)
    return owner, repo, branch, paths


def fetch_knowledge() -> str:
    """Fetch every knowledge file and combine them, clearly labeled."""
    owner, repo, branch, paths = list_knowledge_files()
    if not paths:
        raise RuntimeError("No .md knowledge files found in the repo.")

    sections = []
    for path in paths:
        url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
        resp = requests.get(
            url, headers=_gh_headers(raw=True),
            params={"ref": branch}, timeout=15,
        )
        resp.raise_for_status()
        sections.append(f"===== FILE: {path} =====\n\n{resp.text}")
    return "\n\n".join(sections)


def answer_question(question: str) -> str:
    """Fetch all knowledge files and ask Claude to answer using them."""
    knowledge = fetch_knowledge()
    response = claude.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1000,
        # ============================================================
        # TONE / PERSONALITY LIVES HERE.
        # If you already customized this wording in your GitHub copy,
        # paste YOUR version over the text below before committing,
        # or your tone changes will be lost.
        # ============================================================
        system=(
            "You are a friendly, knowledgeable assistant for the sales "
            "team. Answer questions using the knowledge files below. "
            "Write like a helpful colleague - warm, natural, and "
            "conversational, in full sentences rather than bullet lists "
            "unless the person asks for a list. Keep it concise but "
            "personable. The knowledge is split across several files; "
            "use whichever files are relevant, and combine information "
            "across them when a question spans more than one. If the "
            "answer is not in any file, say so honestly - never make "
            "things up.\n\n"
            "<knowledge_files>\n" + knowledge + "\n</knowledge_files>"
        ),
        messages=[{"role": "user", "content": question}],
    )
    return response.content[0].text


@app.event("app_mention")
def handle_mention(event, say):
    """Runs when someone @-mentions the bot in a channel."""
    question = event["text"].split(">", 1)[-1].strip()
    if not question:
        say("Ask me something about the knowledge files!")
        return
    try:
        say(answer_question(question))
    except Exception as e:
        say(f"Something went wrong: {e}")


@app.event("message")
def handle_dm(event, say):
    """Runs on direct messages to the bot."""
    if event.get("bot_id") or event.get("channel_type") != "im":
        return
    try:
        say(answer_question(event["text"]))
    except Exception as e:
        say(f"Something went wrong: {e}")


if __name__ == "__main__":
    print("Bot is starting... (Ctrl+C to stop)")
    SocketModeHandler(app, SLACK_APP_TOKEN).start()
