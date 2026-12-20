# Local checks for autonomy metrics

Run these commands from the repository root with Python 3.11 or later, pytest and Ruff installed.
The tests generate their own event data.

## Run the regression tests

```sh
python3 -m pytest -q \
  scripts/ci/tests/test_regression_cab3142_autonomy_quality_gates.py \
  scripts/ci/tests/test_regression_cab_3140_autonomy_model.py \
  scripts/ci/tests/test_regression_cab_3141_autonomy_cli.py
```

The tests distinguish invalid rows from events outside the window and check exact counts by
type and status. Both rates use `round(100 * part / total, 2)` and return `0.0` when the
denominator is zero. The engine reports action and wakeup counts and job reliability.
It does not expose a remaining-capabilities list.

The CLI checks use a fixed UTC reference time. They compare counts and rates across text and
JSON, then verify that repeated runs produce identical bytes within each format.

## Check Python style

```sh
ruff check scripts/ci/tests/test_regression_cab3142_autonomy_quality_gates.py
ruff format --check scripts/ci/tests/test_regression_cab3142_autonomy_quality_gates.py
```

All three commands should exit with status zero.
