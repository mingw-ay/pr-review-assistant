"""Offline security scenarios with synthetic credentials and advisory data."""

from assistant import MockProvider, review
from security import gate, redact


def failed_scan(text):
    raise RuntimeError("scanner unavailable")


def demo():
    fake = "sk-" + "RegisteredFixture123456"
    sample = "sk-" + "SyntheticOfflineKey123456"
    example = "+++ b/.env.example\n@@ -0,0 +1 @@\n+API_KEY="
    test = example.replace(".env.example", "tests/test_client.py")
    old = {"demo-lib": "1.0"}
    cases = [
        ("示例占位符", gate(example + "replace-me", {}, {}), 0),
        ("登记的测试值", gate(test + fake, {}, {}), 0),
        ("示例文件泄露", gate(example + sample, {}, {}), 1),
        ("测试文件泄露", gate(test + sample, {}, {}), 1),
        ("历史高危", gate("", old, {"demo-lib": "1.1"}), 0),
        ("新增中危", gate("", {}, {"demo-util": "1.0"}), 0),
        ("新增高危", gate("", {}, old), 1),
        ("新增严重", gate("", old, {"demo-lib": "2.0"}), 1),
        ("扫描器异常", gate("", {}, {}, scanner=failed_scan), 2),
    ]
    for name, result, expected in cases:
        if result.code != expected:
            raise SystemExit(f"结果不符：{name}")
        status = "BLOCK" if result.code else "PASS"
        print(f"{status} [{result.code}] {name} · {result.message}")

    safe = redact(example + sample)
    if sample in safe:
        raise SystemExit("脱敏失败")
    print("AI 请求预览", safe.splitlines()[-1])
    print(review("", "", MockProvider(), scanner=failed_scan).comment)


if __name__ == "__main__":
    demo()
