#!/usr/bin/env python3
"""Send a message and/or file to a Discord channel via the bot REST API.

Auto-loads DISCORD_BOT_TOKEN and DISCORD_HOME_CHANNEL from /root/.hermes/.env
when not already set in the environment. Handles the mandatory User-Agent,
2000-char message chunking, multipart file upload, and 429 rate-limit retry.

Usage:
  DISCORD_BOT_TOKEN=... DISCORD_CHANNEL=... python3 send.py --file foo.md --text bar.md
  python3 send.py --channel 123 --text "literal message"
  python3 send.py --text /path/content.md   # chunked raw text, no attachment
"""
import argparse, json, os, sys, time, uuid, urllib.request, urllib.error

API = "https://discord.com/api/v10"
ENV_FILE = "/root/.hermes/.env"
UA = "DiscordBot (Seven74AI, 1.0)"
CHUNK = 1900


def _load_env():
    if os.environ.get("DISCORD_BOT_TOKEN"):
        return
    if not os.path.exists(ENV_FILE):
        sys.exit("DISCORD_BOT_TOKEN not set and no .env found")
    for line in open(ENV_FILE, encoding="utf-8"):
        if line.startswith("DISCORD_BOT_TOKEN="):
            os.environ["DISCORD_BOT_TOKEN"] = line.split("=", 1)[1].strip()
        elif line.startswith("DISCORD_HOME_CHANNEL="):
            os.environ.setdefault("DISCORD_HOME_CHANNEL", line.split("=", 1)[1].strip())


def _headers(extra=None):
    h = {"Authorization": f"Bot {os.environ['DISCORD_BOT_TOKEN']}", "User-Agent": UA}
    if extra:
        h.update(extra)
    return h


def _post(body, headers, retries=5):
    req = urllib.request.Request(f"{API}/channels/{os.environ['DISCORD_CHANNEL']}/messages",
                                 data=body, method="POST", headers=headers)
    for _ in range(retries):
        try:
            return urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                ra = json.loads(e.read()).get("retry_after", 1.0)
                time.sleep(ra + 0.2)
                continue
            raise
    sys.exit("still rate-limited after retries")


def send_text(text):
    parts, cur = [], ""
    for para in text.split("\n\n"):
        if len(cur) + len(para) + 2 > CHUNK:
            if cur:
                parts.append(cur)
            cur = para
        else:
            cur = cur + "\n\n" + para if cur else para
    if cur:
        parts.append(cur)
    for i, p in enumerate(parts, 1):
        _post(json.dumps({"content": p}).encode(),
              _headers({"Content-Type": "application/json"}))
        print(f"text chunk {i}/{len(parts)}: ok")
    return len(parts)


def send_file(path, caption=None):
    text = open(path, encoding="utf-8").read()
    boundary = uuid.uuid4().hex
    fname = os.path.basename(path)
    ctype = "text/markdown" if path.endswith(".md") else "application/octet-stream"
    fields = []
    if caption:
        fields.append(("content", json.dumps({"content": caption})))
    fields.append(("file", f'name="file"; filename="{fname}"\r\nContent-Type: {ctype}', text))
    parts = [f"--{boundary}\r\n"]
    for name, disp, val in fields:
        parts.append(f'Content-Disposition: form-data; {disp}\r\n\r\n{val}\r\n')
        parts.append(f"--{boundary}\r\n")
    body = "".join(parts[:-1]) + f"--{boundary}--\r\n"
    _post(body.encode("utf-8"),
          _headers({"Content-Type": f"multipart/form-data; boundary={boundary}"}))
    print(f"file {fname}: ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default=None)
    ap.add_argument("--file", default=None, help="path to attach")
    ap.add_argument("--text", default=None, help="literal text or path to a .md/.txt file")
    ap.add_argument("--caption", default=None, help="caption for the file attachment")
    a = ap.parse_args()
    _load_env()
    os.environ["DISCORD_CHANNEL"] = a.channel or os.environ["DISCORD_HOME_CHANNEL"]
    if not os.environ.get("DISCORD_CHANNEL"):
        sys.exit("no channel: pass --channel or set DISCORD_HOME_CHANNEL")
    if a.file:
        send_file(a.file, a.caption)
    if a.text:
        text = open(a.text, encoding="utf-8").read() if os.path.exists(a.text) else a.text
        send_text(text)
    if not a.file and not a.text:
        ap.error("pass --file and/or --text")


if __name__ == "__main__":
    main()
