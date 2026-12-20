# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.services.gitops_writer.paths import canonical_catalog_path, parse_canonical_path


@pytest.mark.parametrize("slug", ["a\tb", "a\nb", "a\u00a0b"])
def test_regression_catalog_whitespace(slug: str) -> None:
    for tenant_id, api_name in [(slug, "petstore"), ("demo", slug)]:
        with pytest.raises(ValueError):
            canonical_catalog_path(tenant_id, api_name)
        with pytest.raises(ValueError):
            parse_canonical_path(f"tenants/{tenant_id}/apis/{api_name}/api.yaml")
