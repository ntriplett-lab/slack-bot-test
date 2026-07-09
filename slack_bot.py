"""
Test Slack bot: reads a knowledge .md file from GitHub and answers
questions about it using the Claude API.

Runs in Socket Mode = no server or public URL needed. Just run this
script on your laptop and the bot comes alive in Slack.

Before running, set these four environment variables (see setup guide):
  SLACK_BOT_TOKEN   - starts with xoxb-
  SLACK_APP_TOKEN   - starts with xapp-
  ANTHROPIC_API_KEY - starts with sk-ant-
  GITHUB_RAW_URL    - the raw URL of your .md file
Optional (only if the GitHub repo is private):
  GITHUB_TOKEN      - a GitHub personal access token
"""

import os
import requests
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


def fetch_knowledge() -> str:
    """Download the current version of the .md file from GitHub."""
    headers = {}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"token {GITHUB_TOKEN}"
    resp = requests.get(GITHUB_RAW_URL, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.text


def answer_question(question: str) -> str:
    """Fetch the knowledge file and ask Claude to answer using it."""
    knowledge = fetch_knowledge()
    response = claude.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1000,
        system=(
            "You are a friendly, knowledgeable sales assistant for the team. "
            "Answer questions using the knowledge file below. Write like a "
            "helpful colleague talking to a coworker — warm, natural, and "
            "conversational, in full sentences rather than bullet-point lists "
            "unless the person specifically asks for a list. Keep it concise "
            "but personable. If something isn't in the file, say so honestly "
            "and don't make it up.\n\n"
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
