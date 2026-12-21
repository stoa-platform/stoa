"""Regression tests for CAB-3216: validate-uac.py directory and OSError inputs."""

from __future__ import annotations

import builtins
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT_PATH = Path(__file__).resolve().parent / "validate-uac.py"

VALID_UAC_YAML = """\
apiVersion: stoa.io/v1
kind: UniversalAPIContract
metadata:
  name: test-tenant
  tier: starter
spec:
  classifications: {}
  security: {}
  rateLimits: {}
  quotas: {}
  observability: {}
  sla: {}
  features: {}
  networking: {}
"""


def _load_validate_uac_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("validate_uac", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_regression_cab_3216_directory_as_uac_file(tmp_path: Path) -> None:
    module = _load_validate_uac_module()
    uac_dir = tmp_path / "uac-dir"
    uac_dir.mkdir()

    is_valid, message = module.validate_uac(str(uac_dir))

    assert is_valid is False
    assert "Not a file" in message
    assert str(uac_dir) in message


def test_regression_cab_3216_directory_as_schema_file(tmp_path: Path) -> None:
    module = _load_validate_uac_module()
    uac_file = tmp_path / "uac.yaml"
    uac_file.write_text(VALID_UAC_YAML, encoding="utf-8")
    schema_dir = tmp_path / "schema-dir"
    schema_dir.mkdir()

    is_valid, message = module.validate_uac(str(uac_file), str(schema_dir))

    assert is_valid is False
    assert "Schema is not a file" in message
    assert str(schema_dir) in message


def test_regression_cab_3216_cli_main_continues_after_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_validate_uac_module()
    uac_dir = tmp_path / "not-a-file-dir"
    uac_dir.mkdir()
    valid_uac = tmp_path / "valid-uac.yaml"
    valid_uac.write_text(VALID_UAC_YAML, encoding="utf-8")

    monkeypatch.setattr(
        sys,
        "argv",
        ["validate-uac.py", str(uac_dir), str(valid_uac)],
    )

    with pytest.raises(SystemExit) as exc_info:
        module.main()

    assert exc_info.value.code == 1
    output = capsys.readouterr().out
    assert f"❌ {uac_dir}" in output
    assert f"Not a file: {uac_dir}" in output
    assert f"✅ {valid_uac}" in output


def test_regression_cab_3216_oserror_when_opening_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_validate_uac_module()
    uac_file = tmp_path / "uac.yaml"
    uac_file.write_text(VALID_UAC_YAML, encoding="utf-8")
    schema_file = tmp_path / "schema.json"
    schema_file.write_text("{}", encoding="utf-8")

    real_open = builtins.open

    def fail_on_schema(file, *args, **kwargs):
        if Path(file) == schema_file:
            raise PermissionError("permission denied")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fail_on_schema)
    is_valid, message = module.validate_uac(str(uac_file), str(schema_file))
    assert is_valid is False
    assert "permission denied" in message

    def fail_on_uac(file, *args, **kwargs):
        if Path(file) == uac_file:
            raise PermissionError("uac unreadable")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fail_on_uac)
    is_valid, message = module.validate_uac(str(uac_file), str(schema_file))
    assert is_valid is False
    assert "uac unreadable" in message
