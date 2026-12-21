# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src import main
from src.config import OperatorSettings


def _assert_operator_namespace(mocker, expected):
    mocker.patch.object(main, "settings", OperatorSettings())
    mocker.patch.object(main, "configure_logging")
    run = mocker.patch.object(main.kopf, "run")

    main.main()

    run.assert_called_once_with(standalone=True, clusterwide=False, namespaces=[expected])


def test_regression_cab_3208_configured_namespace(monkeypatch, mocker):
    monkeypatch.setenv("STOA_OPERATOR_NAMESPACE", "unit-ns")
    _assert_operator_namespace(mocker, "unit-ns")


def test_regression_cab_3208_default_namespace(monkeypatch, mocker):
    monkeypatch.delenv("STOA_OPERATOR_NAMESPACE", raising=False)
    _assert_operator_namespace(mocker, "stoa-system")
