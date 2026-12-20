# CAB-3136 module activity dry run

Run the integration checks from the repository root with Python 3.11 and pytest.

```sh
python3 -m pytest -q scripts/ci/tests -k "dry_run or controles_15min"
```

Use `-k cab3136` to select this scenario alone. No environment variables or live
services are required. The [test file](tests/test_regression_cab3136_module_dry_run.py)
supplies `TICKETS`, `PROCESSES` and `BINDINGS` in memory. It fixes `now=NOW` in UTC
and sets `window_minutes=15`. The inputs represent one window, so the test
does not wait or read running processes.

The full snapshot keeps the API active through an in-progress ticket, the
gateway through a local session, and the portal through both. Only `ci-infra`
and `stoa-go-operator` produce anomalies. The tests compare the serialized
dry-run output across input orders and check that removing excluded tickets
leaves the entire payload unchanged.
