import json
from pathlib import Path

import pytest

from assistant import MockProvider, review


def test_clean_pr_gets_summary_and_review():
    result = review("作者说明", Path("fixtures/clean.diff").read_text(), MockProvider())
    assert result.body.startswith("作者说明")
    assert "去除用户名首尾空格" in result.body
    assert "测试建议" in result.body
    assert "未发现问题" in result.comment


def test_refresh_replaces_only_generated_section():
    diff = Path("fixtures/clean.diff").read_text()
    first = review("原文  ", diff, MockProvider())
    body = first.body + "\n作者补充"
    stale = body.replace("去除用户名首尾空格", "旧摘要")
    assert review(stale, diff, MockProvider()).body == body


def finding(title, score, severity="Medium"):
    return dict(title=title, severity=severity, confidence=score,
                location="orders.py:2", evidence="查询只使用订单 ID",
                suggestion="确认上游权限检查")


def report(*findings):
    class Stub:
        def generate(self, diff):
            return json.dumps(dict(summary="摘要", changes="变更", tests="建议",
                                   findings=findings))
    return review("原文", "diff", Stub())


def test_high_risk_is_advisory_with_evidence_and_confidence():
    comment = report(finding("疑似越权", 0.91, "Critical")).comment
    for part in ("人工复核", "Critical", "疑似越权", "置信度 91%", "orders.py:2",
                 "查询只使用订单 ID", "确认上游权限检查"):
        assert part in comment


def test_filter_before_warning_includes_exact_threshold():
    comment = report(finding("低可信", 0.799, "Critical"), finding("可见", 0.8)).comment
    assert "低可信" not in comment and "人工复核" not in comment
    assert "可见" in comment and "80%" in comment


def test_filtered_report_does_not_claim_no_issues():
    comment = report(finding("猜测", 0.4)).comment
    assert "没有达到" in comment and "80%" in comment and "猜测" not in comment


def test_only_five_highest_priority_findings_are_shown():
    comment = report(finding("尾项", 1, "Low"), finding("末项", 0.8),
                     finding("第三", 0.96), finding("第一", 0.81, "Critical"),
                     finding("第五", 0.82), finding("第二", 0.95, "High"),
                     finding("第四", 0.93)).comment
    assert "尾项" not in comment and "末项" not in comment
    positions = [comment.index(title) for title in ("第一", "第二", "第三", "第四", "第五")]
    assert positions == sorted(positions)


def test_timeout_preserves_body_and_reports_incomplete_review():
    class Timeout:
        def generate(self, diff):
            raise TimeoutError("private")
    result = review("原文", "diff", Timeout())
    assert result.body == "原文"
    assert "未完成" in result.comment and "private" not in result.comment


def test_invalid_json_is_non_blocking():
    class Invalid:
        def generate(self, diff):
            return "not JSON"
    result = review("原文", "diff", Invalid())
    assert result.body == "原文" and "未完成" in result.comment


@pytest.mark.parametrize("score", [-0.1, 1.01, True, None, "0.95", float("nan")])
def test_invalid_confidence_cannot_be_published(score):
    result = report(finding("无效", score))
    assert result.body == "原文" and "未完成" in result.comment


@pytest.mark.parametrize("bad", [None, {}, {"confidence": 1}, finding("标题", 1, "Other"),
                                  finding("", 0.9)])
def test_incomplete_or_unknown_finding_is_not_published(bad):
    assert "未完成" in report(bad).comment


@pytest.mark.parametrize("payload", [[], {}, {"findings": []},
                                     dict(summary="a", changes="b", tests="c", findings={})])
def test_invalid_envelope_leaves_description_intact(payload):
    class Invalid:
        def generate(self, diff):
            return json.dumps(payload)
    result = review("原文", "diff", Invalid())
    assert result.body == "原文" and "未完成" in result.comment


def test_offline_demo_exits_successfully_even_with_high_risk():
    import subprocess
    import sys

    run = subprocess.run([sys.executable, "-m", "assistant"], text=True,
                         capture_output=True, check=True)
    assert "去除用户名首尾空格" in run.stdout
    assert "人工复核" in run.stdout and "置信度 94%" in run.stdout
    assert "重命名参数" not in run.stdout


def test_ambiguous_markers_do_not_swallow_author_text():
    diff = Path("fixtures/clean.diff").read_text()
    body = "<!-- ai-summary:start -->作者误贴了标记\n" + review("", diff, MockProvider()).body
    assert review(body, diff, MockProvider()).body == body


@pytest.mark.parametrize("wrapper", ["```md\n{}\n```", "~~~\n{}\n~~~", "`{}`"])
def test_documented_markers_do_not_overwrite_author_example(wrapper):
    body = wrapper.format("<!-- ai-summary:start -->\n作者手写示例\n<!-- ai-summary:end -->")
    diff = Path("fixtures/clean.diff").read_text()
    assert review(body, diff, MockProvider()).body == body
