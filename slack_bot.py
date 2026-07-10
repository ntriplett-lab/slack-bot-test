"""
Test Slack bot: reads a knowledge .md file from GitHub and answers
questions about it using the Claude API.

Runs in Socket Mode = no server or public URL needed. Just run this
script on your laptop and the bot comes alive in Slack.

Before running, set these four environment variables (see setup guide):
  SLACK_BOT_TOKEN   - starts with xoxb-
  SLACK_APP_TOKEN   - starts with xapp-
  ANTHROPIC_API_KEY - starts with sk-ant-
  GITHUB_RAW_URL    - the raw URL of your .md file (used to figure out
                      the owner/repo/branch/path - not fetched directly)
Optional (only if the GitHub repo is private):
  GITHUB_TOKEN      - a GitHub personal access token

NOTE: fetches go through the GitHub API (api.github.com), not
raw.githubusercontent.com. The raw-content domain doesn't reliably
honor auth tokens for private repos, which caused 404s in testing.
The API endpoint authenticates fine-grained tokens correctly.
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
GITHUB_RAW_URL = os.environ["GITHUB_RAW_URL"]
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")

app = App(token=SLACK_BOT_TOKEN)
claude = Anthropic(api_key=ANTHROPIC_API_KEY)


def _parse_raw_url(raw_url: str):
    """
    Turn a raw.githubusercontent.com URL into (owner, repo, branch, path).

    Example input:
      https://raw.githubusercontent.com/ntriplett-lab/slack-bot-test/main/test-knowledge.md
    Produces:
      owner="ntriplett-lab", repo="slack-bot-test", branch="main",
      path="test-knowledge.md"
    """
    parts = urlparse(raw_url).path.strip("/").split("/")
    owner, repo, branch = parts[0], parts[1], parts[2]
    path = "/".join(parts[3:])
    return owner, repo, branch, path


def fetch_knowledge() -> str:
    """Download the current version of the .md file via the GitHub API."""
    owner, repo, branch, path = _parse_raw_url(GITHUB_RAW_URL)
    api_url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"

    headers = {
        # This media type makes GitHub return the raw file content
        # directly, instead of a JSON blob with base64-encoded content.
        "Accept": "application/vnd.github.raw+json",
    }
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    resp = requests.get(api_url, headers=headers, params={"ref": branch}, timeout=15)
    resp.raise_for_status()
    return resp.text


def answer_question(question: str) -> str:
    """Fetch the knowledge file and ask Claude to answer using it."""
    knowledge = fetch_knowledge()
    response = claude.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1000,
        system=(
            "You are a helpful assistant for a sales team. Answer the "
            "user's question using ONLY the knowledge file below. If the "
            "answer is not in the file, say you couldn't find it there. "
            "Keep answers short and direct.\n\n"
            "<knowledge_file>\n" + knowledge + "\n</knowledge_file>"
        ),
        messages=[{"role": "user", "content": question}],
    )
    return response.content[0].text


@app.event("app_mention")
def handle_mention(event, say):
    """Runs when someone @-mentions the bot in a channel."""
    # Strip the "@botname" part off the front of the message
    question = event["text"].split(">", 1)[-1].strip()
    if not question:
        say("Ask me something about the knowledge file!")
        return
    try:
        say(answer_question(question))
    except Exception as e:
        say(f"Something went wrong: {e}")


@app.event("message")
def handle_dm(event, say):
    """Runs on direct messages to the bot."""
    # Ignore messages from bots (including ourselves) and non-DMs
    if event.get("bot_id") or event.get("channel_type") != "im":
        return
    try:
        say(answer_question(event["text"]))
    except Exception as e:
        say(f"Something went wrong: {e}")


if __name__ == "__main__":
    print("Bot is starting... (Ctrl+C to stop)")
    SocketModeHandler(app, SLACK_APP_TOKEN).start()
