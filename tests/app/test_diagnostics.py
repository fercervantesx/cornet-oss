import zipfile

from cornet.app import diagnostics

SAMPLES = [   # (line, the secret inside it)
    ("key " + "AIza" + "SyA1234567890abcdefghijklmnopqrstuvwx used", "AIza" + "SyA1234567890abcdefghijklmnopqrstuvwx"),
    ("sk-" + "ant-api03-abcdefghijklmnopqrstuvwxyz", "abcdefghijklmnopqrstuvwxyz"),
    ("Authorization: Bearer abcDEF123456_-token.value", "abcDEF123456_-token.value"),
    ("x-goog-api-key: dev-mac-12345678", "dev-mac-12345678"),
    ("hello_token=dev-hello-secret", "dev-hello-secret"),
    ("eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJ1aWQifQ.c2lnbmF0dXJl", "eyJzdWIiOiJ1aWQifQ"),
    ("static " + "ab" * 32, "ab" * 32),
    ("device_token " + "A" * 43, "A" * 43),
]


def test_secrets_and_user_name_are_removed():
    for line, secret in SAMPLES:
        assert secret not in diagnostics.redact(line), line
    assert diagnostics.redact("/Users/someone/dev") == "/Users/[user]/dev"
    assert diagnostics.redact("normal line: stopped: IndexError") == "normal line: stopped: IndexError"


def test_bundle_has_scrubbed_tails(tmp_path):
    support = tmp_path / "support"
    support.mkdir()
    (support / "errors.log").write_text("old\n" * 100_000 + "latest Bearer abcdefgh12345678\n")
    zip_path = diagnostics.make_bundle(tmp_path / "out", support)
    with zipfile.ZipFile(zip_path) as z:
        assert set(z.namelist()) == {"about.txt", "startup.log", "errors.log", "crash.log"}
        errors = z.read("errors.log").decode()
        assert "latest" in errors and "abcdefgh12345678" not in errors and len(errors) < 250_000
        assert "no such log" in z.read("crash.log").decode()
        assert "macOS:" in z.read("about.txt").decode()
