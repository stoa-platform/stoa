"""Release Please #51124207591: GHCR docker push failed (1): unknown blob."""

from subprocess import CompletedProcess
from unittest.mock import Mock, call

import pytest
from push_loaded_image import push_loaded_image

TAG = "ghcr.io/example/portal:1.4.0"
PUSH = ["docker", "push", TAG]


def test_regression_unknown_blob_retries_same_tag_and_returns_digest():
    digest = "sha256:" + "a" * 64
    runner = Mock(
        side_effect=[
            CompletedProcess(PUSH, 1, stdout="", stderr="unknown blob\n"),
            CompletedProcess(PUSH, 0, stdout=f"1.4.0: digest: {digest} size: 1234\n", stderr=""),
        ]
    )
    delays = []

    assert push_loaded_image(TAG, runner=runner, sleep_fn=delays.append) == digest
    assert runner.call_args_list == [call(PUSH), call(PUSH)]
    assert delays == [2.0]


@pytest.mark.parametrize("stdout", ["", "unknown blob\n"])
def test_regression_denied_fails_without_retry_or_delay(stdout):
    runner = Mock(return_value=CompletedProcess(PUSH, 1, stdout=stdout, stderr="denied"))
    delays = []

    with pytest.raises(RuntimeError, match=r"failed \(1\): denied"):
        push_loaded_image(TAG, runner=runner, sleep_fn=delays.append)
    runner.assert_called_once_with(PUSH)
    assert delays == []
