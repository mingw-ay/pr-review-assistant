import io
import json
import subprocess
from http import client
from pathlib import Path
from unittest.mock import Mock

import pytest

from assistant import MockProvider
from ci import advise, github, main

DIFF = Path("fixtures/orders.diff").read_text()
PR = {"body": "作者最新说明", "head": {"sha": "abc"}, "state": "open"}


def run(api, diff=DIFF):
    summary = io.StringIO()
    advise(api, 7, "abc", diff, MockProvider(), summary)
    return summary.getvalue()


def test_first_review_preserves_latest_body_and_posts_one_advisory():
    api = Mock(side_effect=lambda method, path, *args: PR if path == "pulls/7" else [])
    run(api)
    writes = [args for args, _ in api.call_args_list if args[0] != "GET"]
    edit, post = writes
    assert edit[:2] == ("PATCH", "pulls/7")
    assert edit[2]["body"].startswith("作者最新说明\n\n<!-- ai-summary:start -->")
    assert post[:2] == ("POST", "issues/7/comments")
    assert "94%" in post[2]["body"]


def test_push_updates_bot_comment_on_second_page_ignoring_author_copy():
    marker = "<!-- pr-review-assistant -->"
    first = [{"user": {"login": "author"}, "body": marker, "id": 3}] * 100
    second = [{"user": {"login": "github-actions[bot]"}, "body": marker + "\nold", "id": 8}]
    pages = {"pulls/7": PR, "issues/7/comments?per_page=100&page=1": first,
             "issues/7/comments?per_page=100&page=2": second}
    api = Mock(side_effect=lambda method, path, *args: pages[path] if method == "GET" else {})
    run(api)
    writes = [args for args, _ in api.call_args_list if args[0] != "GET"]
    assert [args[:2] for args in writes] == [("PATCH", "pulls/7"), ("PATCH", "issues/comments/8")]
    assert writes[-1][2]["body"].startswith(marker)


def test_denied_write_falls_back_without_copying_author_or_exception():
    api = Mock(side_effect=[PR, PermissionError("private")])
    summary = run(api)
    assert "订单详情" in summary and "94%" in summary
    assert "作者最新说明" not in summary and "private" not in summary


def test_superseded_run_never_writes():
    api = Mock(return_value=dict(PR, head={"sha": "new"}))
    run(api)
    assert all(args[0] == "GET" for args, _ in api.call_args_list)


def test_rest_client_scopes_request_and_rejects_denied_writes(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "team/repo")
    monkeypatch.setenv("GH_TOKEN", "offline")
    connection = Mock()
    monkeypatch.setattr(client, "HTTPSConnection", lambda *a, **kw: connection)
    response = connection.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"id":8}'
    assert github("PATCH", "issues/comments/8", {"body": "更新"}) == {"id": 8}
    method, path, payload, headers = connection.request.call_args.args
    assert path == "/repos/team/repo/issues/comments/8"
    assert json.loads(payload)["body"] == "更新"
    assert headers["Authorization"] == "Bearer offline"
    response.status = 403
    with pytest.raises(PermissionError):
        github("PATCH", "pulls/7", {"body": "x"})


def test_ci_failures_have_opposite_exit_codes(monkeypatch, tmp_path):
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    assert main("ai") == 0
    assert main("security") == 2
    assert "未完成" in summary.read_text()


def test_security_ci_checks_real_git_diff_without_executing_pr(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    git("init", "-q")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("commit", "-qm", "base", "--allow-empty")
    base = git("rev-parse", "HEAD")
    event = tmp_path / "event.json"
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    for value, expected in [("replace-me", 0), ("sk-" + "OfflineSynthetic123456", 1)]:
        Path(".env.example").write_text("API_KEY=" + value)
        git("add", ".env.example")
        git("commit", "-qm", "change")
        event.write_text(json.dumps({"number": 7, "pull_request": {
            "base": {"sha": base}, "head": {"sha": git("rev-parse", "HEAD")}
        }}))
        assert main("security") == expected
    assert value not in summary.read_text()


def test_missing_model_config_falls_back_without_http(tmp_path, monkeypatch):
    event = tmp_path / "event"
    event.write_text('{"number":7,"pull_request":{"base":{"sha":"HEAD"},"head":{"sha":"HEAD"}}}')
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main("ai") == 0
    assert "跳过" in (tmp_path / "summary").read_text()


def test_security_workflow_is_independent_and_enforces_high_severity():
    workflow = Path(".github/workflows/security-gate.yml").read_text()
    assert "python3 -m ci security" in workflow
    assert "actions/dependency-review-action@" in workflow
    assert "fail-on-severity: high" in workflow
    assert "continue-on-error" not in workflow
    assert "OPENAI" not in workflow and "write" not in workflow


def test_ai_workflow_is_advisory_and_serializes_per_pr():
    workflow = Path(".github/workflows/ai-assistant.yml").read_text()
    assert "python3 -m ci ai" in workflow
    assert "continue-on-error: true" in workflow
    assert "pull-requests: write" in workflow and "contents: read" in workflow
    assert "cancel-in-progress: true" in workflow and "github.event.number" in workflow
    assert "pull_request_target" not in workflow
    assert "github.event.pull_request.base.sha" in workflow


def test_replayed_event_is_silent_and_next_push_refreshes_single_comment():
    pr = PR.copy()
    comments = []
    writes = []

    def request(method, path, data=None):
        if method == "GET":
            return pr if path == "pulls/7" else comments
        writes.append((method, path))
        if path == "pulls/7":
            pr.update(data)
        elif method == "POST":
            comments.append(dict(data, id=42, user={"login": "github-actions[bot]"}))
        elif path == "issues/comments/42":
            comments[0].update(data)

    run(request)
    writes.clear()
    run(request)
    assert not writes
    pr["body"] += "\n补充说明"
    run(request, Path("fixtures/clean.diff").read_text())
    assert pr["body"].count("<!-- ai-summary:start -->") == 1
    assert pr["body"].endswith("补充说明")
    assert len(comments) == 1 and "未发现问题" in comments[0]["body"]
    assert writes == [("PATCH", "pulls/7"), ("PATCH", "issues/comments/42")]


def test_block_reports_path_in_summary_without_secret(tmp_path, monkeypatch):
    event = tmp_path / "event"
    event.write_text(json.dumps({"pull_request": {"base": {"sha": "abc"}, "head": {"sha": "def"}}}))
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    value = "sk-" + "SyntheticOfflineKey123456"
    diff = f"+++ b/.env.example\n@@ -0,0 +1 @@\n+{value}\n"
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: diff.encode())
    assert main("security") == 1
    assert ".env.example" in summary.read_text()
    assert value not in summary.read_text()


def test_ci_end_to_end_denied_comment_after_successful_body_edit(tmp_path, monkeypatch):
    event = tmp_path / "event"
    event.write_text(json.dumps({"number": 7, "pull_request": {
        "base": {"sha": "base"}, "head": {"sha": "abc"}
    }}))
    summary = tmp_path / "summary"
    for key, value in {
        "GITHUB_EVENT_PATH": str(event), "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_REPOSITORY": "team/repo", "GH_TOKEN": "your-token-here",
        "OPENAI_BASE_URL": "https://mock.invalid", "OPENAI_MODEL": "offline",
        "OPENAI_API_KEY": "your-api-key-here",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: DIFF.encode())

    def response(status, data):
        reply = Mock(status=status)
        reply.read.return_value = json.dumps(data).encode()
        return reply

    model = Path("fixtures/orders.json").read_text()
    conn = Mock()
    conn.getresponse.side_effect = [
        response(200, {"choices": [{"message": {"content": model}}]}),
        response(200, PR), response(200, {}), response(200, []), response(403, {}),
    ]
    monkeypatch.setattr(client, "HTTPSConnection", lambda *a, **kw: conn)
    assert main("ai") == 0
    assert [args[0] for args, _ in conn.request.call_args_list] == [
        "POST", "GET", "PATCH", "GET", "POST"
    ]
    assert "94%" in summary.read_text() and "作者最新说明" not in summary.read_text()
