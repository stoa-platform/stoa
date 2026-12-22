"""Tests for pushing a loaded image and reading its registry digest."""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
import push_loaded_image as pli  # noqa: E402

DIGEST = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64
TAG = "ghcr.io/example/portal:1.4.0"
PUSH_OK = f"The push refers to repository [ghcr.io/example/portal]\n1.4.0: digest: {DIGEST} size: 1234\n"


def test_parse_image_tags_and_push_digest():
    tags = pli.parse_image_tags(
        "ghcr.io/stoa-platform/portal:1.4.0\n\nghcr.io/stoa-platform/portal:sha-abcd\n"
    )
    assert tags[0] == "ghcr.io/stoa-platform/portal:1.4.0"
    assert pli.digest_from_push_output(PUSH_OK, "ghcr.io/example/portal:1.4.0") == DIGEST
    try:
        pli.digest_from_push_output("pushed\n", "ghcr.io/example/portal:1.4.0")
    except RuntimeError as exc:
        assert "did not report a sha256 digest" in str(exc)
    else:
        raise AssertionError("expected missing digest to fail")
    try:
        pli.parse_image_tags("\n")
    except ValueError:
        pass
    else:
        raise AssertionError("expected empty tags to fail")


def test_push_loaded_image_uses_push_digests_not_inspect():
    tags = "ghcr.io/example/portal:1.4.0\nghcr.io/example/portal:sha-abcd\n"
    calls = []

    def runner(argv, **kwargs):
        calls.append(list(argv))
        if argv[:2] == ["docker", "push"]:
            tag_name = argv[2].rsplit(":", 1)[1]
            stdout = (
                "The push refers to repository [ghcr.io/example/portal]\n"
                f"{tag_name}: digest: {DIGEST} size: 1234\n"
            )
            return SimpleNamespace(returncode=0, stdout=stdout, stderr="")
        raise AssertionError(f"inspect must not be used: {argv}")

    assert pli.push_loaded_image(tags, runner=runner) == DIGEST
    assert calls[0] == ["docker", "push", "ghcr.io/example/portal:1.4.0"]
    assert calls[1] == ["docker", "push", "ghcr.io/example/portal:sha-abcd"]


def test_unknown_blob_retries_only_failed_tag_and_uses_successful_digest(capsys):
    first = "ghcr.io/example/portal:stable"
    runner = Mock(
        side_effect=[
            SimpleNamespace(returncode=0, stdout=PUSH_OK.replace("1.4.0", "stable"), stderr=""),
            SimpleNamespace(
                returncode=1, stdout=PUSH_OK.replace(DIGEST, OTHER), stderr="unknown blob"
            ),
            SimpleNamespace(returncode=0, stdout=PUSH_OK, stderr=""),
        ]
    )
    delays = []

    assert pli.push_loaded_image(f"{first}\n{TAG}", runner, sleep_fn=delays.append) == DIGEST
    assert runner.call_args_list == [
        call(["docker", "push", first]),
        call(["docker", "push", TAG]),
        call(["docker", "push", TAG]),
    ]
    assert delays == [2.0]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "2/3" in captured.err and "2s" in captured.err


@pytest.mark.parametrize(
    "error",
    [
        "502 Bad Gateway",
        "HTTP 503",
        "504",
        "429",
        "Too Many Requests",
        "i/o timeout",
        "temporary failure",
        "connection reset by peer",
        "unexpected EOF",
        "TLS handshake",
        "manifest unknown",
    ],
)
def test_transient_push_errors_on_stdout(error):
    runner = Mock(
        side_effect=[
            SimpleNamespace(returncode=1, stdout=error, stderr=""),
            SimpleNamespace(returncode=0, stdout=PUSH_OK, stderr=""),
        ]
    )
    delays = []
    assert pli.push_loaded_image(TAG, runner, sleep_fn=delays.append) == DIGEST
    assert delays == [2.0]


@pytest.mark.parametrize(
    "error",
    [
        "denied",
        "unauthorized",
        "invalid reference format",
        "unknown error",
        "unauthorized: token timeout",
        "denied: 503",
        "error 15029",
        "image ghcr.io/example/timeout:503 does not exist locally",
        "image ghcr.io/example/portal:503 does not exist locally",
    ],
)
def test_permanent_or_unrecognized_push_error_stops_immediately(error, capsys):
    runner = Mock(return_value=SimpleNamespace(returncode=1, stdout="", stderr=error))
    delays = []
    with pytest.raises(RuntimeError, match=error):
        pli.push_loaded_image(TAG, runner, sleep_fn=delays.append)
    runner.assert_called_once_with(["docker", "push", TAG])
    assert delays == []
    assert capsys.readouterr().err == ""


def test_persistent_transient_error_exhausts_attempts_with_exponential_backoff(capsys):
    runner = Mock(
        side_effect=[
            SimpleNamespace(returncode=1, stdout="", stderr=f"unknown blob {i}") for i in range(4)
        ]
    )
    delays = []
    with pytest.raises(RuntimeError, match="unknown blob 3"):
        pli.push_loaded_image(TAG, runner, max_attempts=4, base_delay=0.5, sleep_fn=delays.append)
    assert runner.call_count == 4
    assert delays == [0.5, 1.0, 2.0]
    messages = capsys.readouterr().err.splitlines()
    assert len(messages) == 3
    for attempt, (message, delay) in enumerate(zip(messages, delays, strict=True), start=2):
        assert f"{attempt}/4" in message and f"{delay:g}s" in message


@pytest.mark.parametrize("options", [{"max_attempts": 0}, {"base_delay": -1}])
def test_invalid_retry_options_fail_before_push(options):
    runner = Mock()
    with pytest.raises(ValueError):
        pli.push_loaded_image(TAG, runner, **options)
    runner.assert_not_called()


def test_digest_from_push_output_rejects_malformed_unrelated_and_wrong_tag():
    bad_outputs = [
        f"1.4.0: digest: {DIGEST}f size: 1234\n",
        f"1.4.0: digest: {DIGEST[:-1]} size: 1234\n",
        f"1.4.0: digest: sha256:{'A' * 64} size: 1234\n",
        f"Layer digest: {DIGEST}\n",
        f"digest: {DIGEST} size: 1234\n",
        f"other-tag: digest: {DIGEST} size: 1234\n",
        f"1.4.0-rc.1: digest: {DIGEST} size: 1234\n",
        f"1.4.0: digest: {DIGEST} size: 1234 trailing\n",
    ]
    for output in bad_outputs:
        try:
            pli.digest_from_push_output(output, "ghcr.io/example/portal:1.4.0")
        except RuntimeError as exc:
            assert "did not report a sha256 digest" in str(exc)
        else:
            raise AssertionError(f"expected rejection for output: {output!r}")


def test_push_loaded_image_rejects_reused_first_tag_summary():
    tags = "ghcr.io/example/portal:1.4.0\nghcr.io/example/portal:sha-abcd\n"

    def runner(argv, **kwargs):
        return SimpleNamespace(returncode=0, stdout=PUSH_OK, stderr="")

    try:
        pli.push_loaded_image(tags, runner=runner)
    except RuntimeError as exc:
        assert "ghcr.io/example/portal:sha-abcd did not report a sha256 digest" in str(exc)
    else:
        raise AssertionError("expected wrong-tag summary to fail")


def test_push_loaded_image_rejects_divergent_tag_digests():
    tags = "ghcr.io/example/portal:1.4.0\nghcr.io/example/portal:sha-abcd\n"

    def runner(argv, **kwargs):
        if argv[-1].endswith(":1.4.0"):
            return SimpleNamespace(returncode=0, stdout=PUSH_OK, stderr="")
        return SimpleNamespace(
            returncode=0,
            stdout=f"sha-abcd: digest: {OTHER} size: 99\n",
            stderr="",
        )

    try:
        pli.push_loaded_image(tags, runner=runner)
    except RuntimeError as exc:
        assert "divergent digests" in str(exc)
    else:
        raise AssertionError("expected divergent digests to fail")


def test_cli_writes_digest(tmp_path, monkeypatch):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("IMAGE_TAGS", "ghcr.io/example/portal:1.4.0")

    def runner(argv, **kwargs):
        return SimpleNamespace(returncode=0, stdout=PUSH_OK, stderr="")

    monkeypatch.setattr(pli, "default_runner", runner)
    assert pli.main([]) == 0
    assert output.read_text() == f"digest={DIGEST}\n"


def test_cli_rejects_failed_push(tmp_path, monkeypatch):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("IMAGE_TAGS", "ghcr.io/example/portal:1.4.0")

    def runner(argv, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="denied")

    monkeypatch.setattr(pli, "default_runner", runner)
    assert pli.main([]) == 1
    assert not output.exists()


def test_cli_rejects_missing_push_digest(tmp_path, monkeypatch):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("IMAGE_TAGS", "ghcr.io/example/portal:1.4.0")

    def runner(argv, **kwargs):
        return SimpleNamespace(returncode=0, stdout="pushed\n", stderr="")

    monkeypatch.setattr(pli, "default_runner", runner)
    assert pli.main([]) == 1
    assert not output.exists()
