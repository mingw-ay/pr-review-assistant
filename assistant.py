import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from provider import OpenAIProvider, ProviderError
from security import redact, scan

SEVERITIES = ("Critical", "High", "Medium", "Low")
MIN_CONFIDENCE = 0.8
MAX_FINDINGS = 5
FIXTURES = Path(__file__).parent / "fixtures"


class MockProvider:
    def generate(self, diff: str) -> str:
        for path in FIXTURES.glob("*.diff"):
            if path.read_text() == diff:
                return path.with_suffix(".json").read_text()
        raise ValueError("没有匹配的离线样本")


@dataclass(frozen=True)
class Review:
    body: str
    comment: str


def render(findings):
    if not findings:
        return "本次 AI 审查未发现问题。"
    findings = [item for item in findings if item["confidence"] >= MIN_CONFIDENCE]
    if not findings:
        return f"没有达到 {MIN_CONFIDENCE:.0%} 置信度门槛的建议。"
    findings.sort(key=lambda item: (SEVERITIES.index(item["severity"]), -item["confidence"]))
    findings = findings[:MAX_FINDINGS]
    sections = ["## AI Review"]
    if any(item["severity"] in ("Critical", "High") for item in findings):
        sections.append("> ⚠️ **高风险发现，请优先人工复核。**")
    for item in findings:
        sections.append(
            f"### {item['severity']} · {item['title']} · 置信度 {item['confidence']:.0%}\n\n"
            f"`{item['location']}` — {item['evidence']}\n\n"
            f"建议：{item['suggestion']}"
        )
    return "\n\n".join(sections)


def require_text(record, fields):
    if not isinstance(record, dict):
        raise ValueError("expected object")
    for key in fields:
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise ValueError(key)


def parse_response(raw):
    data = json.loads(raw)
    require_text(data, ("summary", "changes", "tests"))
    if not isinstance(data.get("findings"), list):
        raise ValueError("findings")
    for item in data["findings"]:
        require_text(item, ("title", "location", "evidence", "suggestion"))
        if item.get("severity") not in SEVERITIES:
            raise ValueError("severity")
        score = item.get("confidence")
        if type(score) not in (int, float) or not 0 <= score <= 1:
            raise ValueError("invalid confidence")
    return data


def update_description(body, data):
    description = (
        f"## {data['summary']}\n\n{data['changes']}\n\n"
        f"**测试建议**  {data['tests']}"
    )
    return merge_block(body, f"<!-- ai-summary:start -->\n{description}\n<!-- ai-summary:end -->")


def merge_block(body, block):
    start, end = "<!-- ai-summary:start -->", "<!-- ai-summary:end -->"
    before, marker, rest = body.partition(start)
    content, closed, after = rest.partition(end)
    if not marker and end not in body:
        return body + "\n\n" + block if body else block
    if closed and body.count(start) == body.count(end) == 1:
        # Only replace standalone markers outside Markdown code examples.
        if (before and not before.endswith("\n")) or (after and not after.startswith(("\n", "\r\n"))):
            return body
        if not content.startswith(("\n", "\r\n")) or not content.endswith("\n"):
            return body
        fence = None
        for line in before.splitlines():
            if fence:
                if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                    fence = None
            elif opening := re.match(r"^ {0,3}(`{3,}|~{3,})", line):
                fence = opening[1]
        if fence:
            return body
        return before + block + after
    # Ambiguous markers: preserve the entire author text.
    return body


def review(body, diff, provider, *, scanner=scan):
    try:
        safe_diff = redact(diff, scanner)
    except Exception:
        return Review(body, "本地扫描或脱敏未完成，已跳过 AI 请求。")
    try:
        data = parse_response(provider.generate(safe_diff))
    except ProviderError as error:
        return Review(body, f"AI 审查未完成，{error}。")
    except TimeoutError:
        return Review(body, "AI 审查未完成，模型请求超时。")
    except ValueError:
        return Review(body, "AI 审查未完成，无法读取有效的模型结果。")
    return Review(update_description(body, data), render(data["findings"]))


def configured_provider():
    return OpenAIProvider(
        os.environ["OPENAI_BASE_URL"].strip(),
        os.environ["OPENAI_API_KEY"].strip(),
        os.environ["OPENAI_MODEL"].strip(),
    )


def live_demo():
    try:
        provider = configured_provider()
    except (KeyError, ValueError):
        print("已跳过真实请求，请检查 OPENAI_BASE_URL、OPENAI_API_KEY 和 OPENAI_MODEL。")
        return
    diff = (FIXTURES / "orders.diff").read_text()
    result = review("作者说明：请关注兼容性。", diff, provider)
    print(f"{result.body}\n\n{result.comment}")


def demo():
    provider = MockProvider()
    for path in sorted(FIXTURES.glob("*.diff")):
        result = review("作者说明：请关注兼容性。", path.read_text(), provider)
        print(f"# 离线样例 · {path.name}\n\n{result.body}\n\n{result.comment}\n")


if __name__ == "__main__":
    demo()
