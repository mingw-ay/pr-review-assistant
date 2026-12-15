import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Result:
    code: int
    message: str


EXEMPT = {("tests/test_client.py", "sk-" + "RegisteredFixture123456")}
PLACEHOLDERS = {"your-api-key-here", "replace-me", "your-token-here"}


def scan(text):
    tokens = re.findall(r"(?:sk-|gh[pousr]_|github_pat_)[\w-]{16,}", text)
    field_name = r"\b\w*(?:api_?key|token|password|secret)\b"
    defaults = re.finditer(
        rf"""(?i)\bos\.(?:getenv|environ\.get)\(\s*["']{field_name}["']\s*,\s*"""
        r"""(?:default\s*=\s*)?(["'])([^\n]+?)\1\s*\)""", text
    )
    values = set(tokens)
    values.update(match[2] for match in defaults)
    assignments = re.finditer(
        rf"""(?i){field_name}["']?[ \t]*"""
        r"(?::[ \t]*(?:str|bytes|Optional\[str\])[ \t]*=|[:=])(?!=)[ \t]*"
        r"""(?:"([^"\n]+)"|'([^'\n]+)'|([^\s"',;]+))""", text
    )
    for match in assignments:
        value = match[match.lastindex]
        if match[3]:
            prefix = text[text.rfind("\n", 0, match.start()) + 1:match.start()]
            field = match[0][:match.start(3) - match.start()].rstrip()
            if field.endswith(":") and re.fullmatch(r"(?:str|bytes|Optional\[str\])[),:]*", value):
                continue
            if prefix.endswith(("self.", "cls.")) and field.endswith("=") and value == field[:-1].strip():
                continue
        if re.fullmatch(r"\$\{[A-Za-z_]\w*\}", value):
            continue
        fallback = re.fullmatch(r"\$\{[A-Za-z_]\w*:?[-=](.+)\}", value)
        if fallback:
            value = fallback[1]
        if match[3] and value.startswith(("os.getenv(", "os.environ[")):
            continue
        if value != "sk-":
            values.add(value)
    return values - PLACEHOLDERS


def detected_values(diff, scanner):
    values = scanner(diff)
    if not isinstance(values, (set, list, tuple)) or not all(
        isinstance(value, str) and value and value in diff for value in values
    ):
        raise ValueError("invalid scanner result")
    return set(values)


def redact(diff, scanner=scan):
    values = detected_values(diff, scanner)
    for value in sorted(values, key=len, reverse=True):
        diff = diff.replace(value, "[REDACTED]")
    if any(value in diff for value in values):
        raise ValueError("incomplete redaction")
    return diff


DATABASE = Path(__file__).parent / "fixtures/security/advisories.json"


def normalize(packages):
    normalized = {}
    for name, version in packages.items():
        key = re.sub(r"[-_.]+", "-", name.lower())
        if not key or key in normalized or not isinstance(version, str) or not version.strip():
            raise ValueError("invalid inventory")
        normalized[key] = version.strip()
    return normalized


def dependencies(base, head):
    base, head = normalize(base), normalize(head)
    for row in json.loads(DATABASE.read_text()):
        if row["severity"] not in ("High", "Critical"):
            continue
        package = row["package"]
        if head.get(package) in row["versions"] and base.get(package) not in row["versions"]:
            return Result(1, f"{package} {row['id']} {row['severity']}")
    return Result(0, "通过")


def gate(diff, base, head, *, scanner=scan):
    try:
        values = detected_values(diff, scanner)
        result = check_additions(diff, values)
        return result if result.code else dependencies(base, head)
    except Exception:
        return Result(2, "安全扫描未完成")


def check_additions(diff, values):
    path = "unknown"
    in_hunk = False
    for line in diff.split("\n"):  # Git prefixes LF-delimited lines only.
        if line.startswith("diff --git "):
            in_hunk = False
            path = "unknown"
        elif line.startswith("@@ "):
            in_hunk = True
        elif not in_hunk and line.startswith("+++ b/"):
            path = line[6:]
        elif line.startswith("+") and any(
            (path, value) not in EXEMPT for value in values if value in line
        ):
            return Result(1, f"密钥泄露风险 {path}")
    return Result(0, "通过")


def main():
    import sys

    try:
        request = json.load(sys.stdin)
        result = gate(request["diff"], request["base"], request["head"])
    except (ValueError, KeyError, TypeError):
        result = Result(2, "输入无效")
    print("BLOCK" if result.code else "PASS", result.message)
    return result.code


if __name__ == "__main__":
    raise SystemExit(main())
