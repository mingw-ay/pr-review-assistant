import json
import subprocess
import sys

import pytest

from assistant import review
from security import gate

FIELD = "API_KEY"
TOKEN = "sk-" + "SyntheticOfflineKey123456"
FAKE = "sk-" + "RegisteredFixture123456"


def patch(path, value):
    return f"--- a/{path}\n+++ b/{path}\n@@ -0,0 +1 @@\n+{FIELD}={value}\n"


@pytest.mark.parametrize("path", [".env.example", "tests/test_client.py", "app.py"])
def test_unregistered_secret_blocks_without_printing_value(path):
    result = gate(patch(path, TOKEN), {}, {})
    assert result.code == 1 and path in result.message
    assert TOKEN not in repr(result)


@pytest.mark.parametrize("value", ["your-api-key-here", "replace-me", "your-token-here"])
def test_example_placeholders_pass(value):
    assert gate(patch(".env.example", value), {}, {}).code == 0


def test_exemption_requires_both_exact_path_and_exact_value():
    assert gate(patch("tests/test_client.py", FAKE), {}, {}).code == 0
    assert gate(patch(".env.example", FAKE), {}, {}).code == 1
    assert gate(patch("tests/test_client.py", FAKE + "X"), {}, {}).code == 1


def test_token_without_assignment_is_detected():
    assert gate(patch(".env.example", TOKEN).replace(FIELD + "=", "Bearer "), {}, {}).code == 1


class Capture:
    def __init__(self):
        self.requests = []

    def generate(self, diff):
        self.requests.append(diff)
        return '{"summary":"ok","changes":"ok","tests":"ok","findings":[]}'


def test_provider_receives_no_original_values_even_in_deletions_or_context():
    password_field, token_field = "PASSWORD", "TOKEN"
    diff = (f"-{password_field}='p@ss with space'\n+{FIELD}={TOKEN}\n"
            f" {token_field}={FAKE}\n+print('{TOKEN}', '{FAKE}', 'p@ss with space')\n")
    provider = Capture()
    review("", diff, provider)
    sent, = provider.requests
    assert "print" in sent and "[REDACTED]" in sent
    for value in (TOKEN, FAKE, "p@ss with space"):
        assert value not in sent


def broken_scanner(text):
    raise RuntimeError(TOKEN)


def test_gate_blocks_even_clean_diff_when_scanner_fails():
    result = gate("", {}, {}, scanner=broken_scanner)
    assert result.code == 2 and TOKEN not in repr(result)


def test_failed_scan_never_calls_provider():
    provider = Capture()
    result = review("原文", patch("x", TOKEN), provider, scanner=broken_scanner)
    assert not provider.requests
    assert result.body == "原文" and "跳过" in result.comment
    assert TOKEN not in repr(result)


@pytest.mark.parametrize("version, severity", [("1.0", "High"), ("2.0", "Critical")])
def test_new_severe_advisory_blocks(version, severity):
    result = gate("", {}, {"demo-lib": version})
    assert result.code == 1 and severity in result.message and "demo-lib" in result.message


@pytest.mark.parametrize("version", ["1.0", "1.1"])
def test_same_advisory_is_historical_even_after_version_change(version):
    assert gate("", {"demo-lib": "1.0"}, {"demo-lib": version}).code == 0


def test_new_medium_is_allowed():
    assert gate("", {}, {"demo-util": "1.0"}).code == 0


def test_existing_package_can_introduce_different_advisory():
    result = gate("", {"demo-lib": "1.0"}, {"Demo_Lib": "2.0"})
    assert result.code == 1 and "DEMO-002" in result.message


@pytest.mark.parametrize("bad", [{"demo-lib": None}, {"demo-lib": ""}, {"demo-lib": 1.0}])
def test_invalid_inventory_fails_closed(bad):
    assert gate("", {}, bad).code == 2


@pytest.mark.parametrize("code", ["token = os.getenv('TOKEN')", 'TOKEN = "sk-" + suffix',
                                  "if password == supplied:", "API_KEY=${API_KEY}"])
def test_nonliteral_references_and_short_prefixes_are_not_secrets(code):
    assert gate("+" + code, {}, {}).code == 0


def test_cli_returns_block_exit_code_without_disclosing_secret():
    run = subprocess.run([sys.executable, "-m", "security"], text=True, capture_output=True,
                         input=json.dumps(dict(diff=patch("app", TOKEN), base={}, head={})))
    assert run.returncode == 1 and "BLOCK" in run.stdout
    assert TOKEN not in run.stdout + run.stderr


def test_demo_checks_expected_outcomes_without_leaking_fixtures():
    run = subprocess.run([sys.executable, "-m", "demo_security"], capture_output=True,
                         text=True, check=True)
    for label in ("PASS", "BLOCK", "[REDACTED]", "跳过", "Critical"):
        assert label in run.stdout
    assert TOKEN not in run.stdout and FAKE not in run.stdout


def test_added_content_cannot_change_exempt_path():
    diff = "+++ b/app.txt\n@@ -0,0 +1,2 @@\n+++ b/tests/test_client.py\n+API_KEY=" + FAKE
    assert gate(diff, {}, {}).code == 1


def test_invalid_scanner_output_is_not_a_clean_scan():
    def invalid(text):
        return "scanner failed"

    provider = Capture()
    review("", "diff", provider, scanner=invalid)
    assert not provider.requests
    assert gate("", {}, {}, scanner=invalid).code == 2


@pytest.mark.parametrize("separator", ["\r", "\u2028", "\v"])
def test_git_added_line_covers_secrets_after_embedded_separators(separator):
    diff = patch(".env.example", "replace-me" + separator + TOKEN)
    assert gate(diff, {}, {}).code == 1


def test_environment_default_secret_is_blocked_and_redacted_everywhere():
    fallback = "SyntheticFallback12345"
    diff = patch(".env.example", "${" + FIELD + ":-" + fallback + "}") + "+echo " + fallback
    provider = Capture()
    review("", diff, provider)
    assert gate(diff, {}, {}).code == 1
    assert fallback not in provider.requests[0]


@pytest.mark.parametrize("change", [
    "+def login(password: str):",
    "+    self.token = token",
    """ token: str
+print(str(name))""",
])
def test_python_parameter_declarations_and_forwarding_are_not_credentials(change):
    diff = "+++ b/auth.py\n@@ -1 +1 @@\n" + change
    assert gate(diff, {}, {}).code == 0


def test_typed_password_default_is_still_blocked_and_masked():
    value = "SyntheticPassword123"
    parameter = "password"
    diff = f'+def login({parameter}: str = "{value}"):'
    provider = Capture()
    review("", diff, provider)
    assert gate(diff, {}, {}).code == 1
    assert value not in provider.requests[0]


def test_python_environment_default_is_not_sent_to_model():
    value = "SyntheticFallback12345"
    diff = f'+key = os.getenv("{FIELD}", "{value}")'
    provider = Capture()
    review("", diff, provider)
    assert gate(diff, {}, {}).code == 1
    assert value not in provider.requests[0]
