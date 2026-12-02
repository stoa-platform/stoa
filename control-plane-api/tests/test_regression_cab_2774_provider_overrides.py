# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.services.git_provider import GitProvider
from src.services.git_service import GitLabService
from src.services.github_service import GitHubService


@pytest.mark.parametrize("provider", [GitLabService, GitHubService])
def test_regression_cab_2774_overrides_list_mcp_servers(provider: type[GitProvider]) -> None:
    assert provider.list_mcp_servers is not GitProvider.list_mcp_servers


@pytest.mark.parametrize("provider", [GitLabService, GitHubService])
def test_regression_cab_2774_overrides_list_all_mcp_servers(provider: type[GitProvider]) -> None:
    assert provider.list_all_mcp_servers is not GitProvider.list_all_mcp_servers
