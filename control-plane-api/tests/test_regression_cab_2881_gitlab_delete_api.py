"""Regression coverage for atomic GitLab API deletion."""

import pytest
from gitlab.exceptions import GitlabCreateError

from tests.test_git_service import _connected_service, _gitlab_create_error


async def test_regression_cab_2881_failed_delete_commit_propagates_without_fallback() -> None:
    service = _connected_service()
    project = service._project
    api_path = "tenants/acme/apis/weather"
    api_file = f"{api_path}/api.yaml"
    openapi_file = f"{api_path}/openapi.yaml"
    project.repository_tree.return_value = [
        {"type": "blob", "path": api_file},
        {"type": "tree", "path": f"{api_path}/policies"},
        {"type": "blob", "path": openapi_file},
    ]
    commit_error = _gitlab_create_error("delete commit rejected")
    project.commits.create.side_effect = commit_error

    with pytest.raises(GitlabCreateError) as raised:
        await service.delete_api("acme", "weather")

    assert raised.value is commit_error
    project.commits.create.assert_called_once()
    actions = project.commits.create.call_args.args[0]["actions"]
    assert sorted(actions, key=lambda action: action["file_path"]) == [
        {"action": "delete", "file_path": api_file},
        {"action": "delete", "file_path": openapi_file},
    ]
    project.files.delete.assert_not_called()
    project.files.get.return_value.delete.assert_not_called()
