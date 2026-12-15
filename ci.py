import html
import json
import os
import subprocess
import sys
from http import client
from pathlib import Path

from assistant import configured_provider, merge_block, review
from security import check_additions, detected_values, redact, scan


def advise(api, number, sha, diff, provider, summary):
    pull = f"pulls/{number}"
    result = review("", diff, provider)
    try:
        pr = api("GET", pull)
        if pr["head"]["sha"] != sha or pr["state"] != "open":
            print("PR 已更新或关闭，跳过发布。", file=summary)
            return
        body = pr["body"] or ""
        updated = merge_block(body, result.body) if result.body else body
        if updated != body:
            api("PATCH", pull, {"body": updated})
        upsert(api, number, result.comment)
    except Exception:
        print("无法写入 PR。", result.body, result.comment, sep="\n\n", file=summary)


MARKER = "<!-- pr-review-assistant -->"


def upsert(api, number, comment):
    path = f"issues/{number}/comments"
    body = f"{MARKER}\n{comment}"
    page = 1
    while True:
        items = api("GET", f"{path}?per_page=100&page={page}")
        for item in items:
            if (item["user"]["login"] == "github-actions[bot]"
                    and item["body"].startswith(MARKER)):
                if item["body"] != body:
                    api("PATCH", f"issues/comments/{item['id']}", {"body": body})
                return
        if len(items) < 100:
            api("POST", path, {"body": body})
            return
        page += 1


def github(method, path, data=None):
    headers = {
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "User-Agent": "pr-review-assistant",
        "Content-Type": "application/json",
    }
    route = f"/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    payload = json.dumps(data).encode() if data is not None else None
    conn = client.HTTPSConnection("api.github.com", timeout=20)
    try:
        conn.request(method, route, payload, headers)
        response = conn.getresponse()
        if response.status in (401, 403):
            raise PermissionError
        if response.status not in (200, 201):
            raise RuntimeError("GitHub request failed")
        return json.loads(response.read())
    finally:
        conn.close()


def read_diff(base, head):
    raw = subprocess.check_output([
        "git", "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
        "--no-color", f"{base}...{head}", "--",
    ], stderr=subprocess.DEVNULL)
    return raw.decode("utf-8", errors="replace")


def main(mode):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        try:
            event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
            pr = event["pull_request"]
            sha = pr["head"]["sha"]
            diff = read_diff(pr["base"]["sha"], sha)
            if mode == "security":
                result = check_additions(diff, detected_values(diff, scan))
                message = redact(result.message) if result.code else "密钥检查通过。"
                print(f"<pre>{html.escape(message)}</pre>", file=summary)
                return result.code
            try:
                provider = configured_provider()
            except (KeyError, ValueError):
                print("缺少有效模型配置，已跳过 AI 审查。", file=summary)
                return 0
            advise(github, event["number"], sha, diff, provider, summary)
            return 0
        except Exception:
            print("检查未完成。", file=summary)
            return 0 if mode == "ai" else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
