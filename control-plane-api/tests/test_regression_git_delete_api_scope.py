"""Deleting one API must delete one folder of the catalog repository.

``emit_api_deleted()`` sends ``api_id`` only. The worker read ``name``, got an
empty string and asked for the deletion of ``tenants/<tenant>/apis/``, the
parent folder of every API of the tenant.

These tests chain the real publisher, the real worker and the real Git
services. Only the Kafka producer and the Git client are fakes.
"""

from __future__ import annotations

import json
import posixpath
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import gitlab
import pytest
from github import GithubException

from src.config import settings
from src.services.git_service import GitLabService
from src.services.github_service import GitHubService
from src.services.kafka_service import KafkaService
from src.workers.git_sync_worker import GIT_SYNC_RETRIES_TOTAL, GIT_SYNC_TOTAL, GitSyncWorker

WEATHER = {
    "tenants/acme/apis/weather-api/api.yaml": "id: weather-api\nname: weather-api\n",
    "tenants/acme/apis/weather-api/policies/.gitkeep": "",
}
OTHERS = {
    "tenants/acme/tenant.yaml": "id: acme\n",
    "tenants/acme/apis/.gitkeep": "",
    "tenants/acme/apis/billing-api/api.yaml": "id: billing-api\n",
    "tenants/acme/apis/billing-api/policies/.gitkeep": "",
    "tenants/globex/apis/weather-api/api.yaml": "id: weather-api\n",
}

# Empty names point at the parent folder, the others leave the API folder.
UNSAFE_NAMES = ["", " ", ".", "..", "../../globex/apis/weather-api", "billing-api/policies", "/"]


class FakeGithubRepo:
    """In-memory repository with the PyGithub calls that GitHubService makes.

    ``get_contents`` normalizes the path, because the GitHub API redirects
    ``dir/`` to ``dir`` and PyGithub follows the redirect.
    """

    def __init__(self, files: dict[str, str]) -> None:
        self.files = dict(files)
        self.calls: list[str] = []
        self.commits: list[str] = []
        self._staged: list[dict[str, Any]] = []

    def get_contents(self, path: str, ref: str) -> Any:
        self.calls.append(f"get_contents {path}")
        path = posixpath.normpath(path)
        if path in self.files:
            return SimpleNamespace(type="file", path=path, decoded_content=self.files[path].encode())
        names = {f[len(path) + 1 :].split("/")[0] for f in self.files if f.startswith(f"{path}/")}
        if not names:
            raise GithubException(404, {"message": "Not Found"}, {})
        children = [f"{path}/{name}" for name in sorted(names)]
        return [SimpleNamespace(type="file" if c in self.files else "dir", path=c) for c in children]

    def get_git_ref(self, _ref: str) -> Any:
        self.calls.append("get_git_ref")
        return SimpleNamespace(object=SimpleNamespace(sha="base"), edit=self._apply)

    def get_git_tree(self, _sha: str) -> Any:
        return SimpleNamespace()

    def get_git_commit(self, _sha: str) -> Any:
        return SimpleNamespace()

    def create_git_tree(self, elements: list[Any], base_tree: Any) -> Any:
        self._staged = [element._identity for element in elements]
        return SimpleNamespace()

    def create_git_commit(self, message: str, _tree: Any, _parents: list[Any]) -> Any:
        self.commits.append(message)
        return SimpleNamespace(sha="0123456789", html_url="")

    def _apply(self, _sha: str) -> None:
        for element in self._staged:
            if "content" in element:
                self.files[element["path"]] = element["content"]
            else:
                del self.files[element["path"]]


class FakeGitlabProject:
    """In-memory project with the python-gitlab calls that GitLabService makes."""

    def __init__(self, files: dict[str, str]) -> None:
        self.id = 42
        self.branches = MagicMock()
        self.paths = set(files)
        self.calls: list[str] = []
        self.commits = SimpleNamespace(create=self._commit)
        self.files = SimpleNamespace(get=self._get)

    def repository_tree(self, path: str, ref: str, recursive: bool) -> list[dict[str, str]]:
        self.calls.append(f"repository_tree {path}")
        found = [p for p in sorted(self.paths) if p.startswith(f"{posixpath.normpath(path)}/")]
        if not found:
            raise gitlab.exceptions.GitlabGetError("404 invalid revision or path Not Found", 404)
        return [{"type": "blob", "path": p} for p in found]

    def _get(self, path: str, ref: str) -> Any:
        self.calls.append(f"files.get {path}")
        raise gitlab.exceptions.GitlabGetError("404 File Not Found", 404)

    def _commit(self, data: dict[str, Any]) -> None:
        self.calls.append("commits.create")
        self.paths -= {action["file_path"] for action in data["actions"]}


def _github(files: dict[str, str]) -> tuple[GitHubService, FakeGithubRepo]:
    repo = FakeGithubRepo(files)
    service = GitHubService()
    service._gh = SimpleNamespace(get_repo=lambda _project_id: repo)  # type: ignore[assignment]
    return service, repo


def _gitlab(files: dict[str, str]) -> tuple[GitLabService, FakeGitlabProject]:
    project = FakeGitlabProject(files)
    service = GitLabService()
    service._gl = MagicMock()
    service._gl.projects.get.return_value = project
    service._project = project  # type: ignore[assignment]
    return service, project


def _worker(git: Any) -> GitSyncWorker:
    worker = GitSyncWorker()
    worker._github_service = git
    worker._retry_delays = [0]
    return worker


def _count(status: str, operation: str = "deleted") -> float:
    return GIT_SYNC_TOTAL.labels(status=status, operation=operation)._value.get()


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Publish with the real KafkaService and return the event it sends."""
    monkeypatch.setattr(settings, "KAFKA_ENABLED", True)

    async def _publish(emitter: str, *args: Any) -> dict[str, Any]:
        service = KafkaService()
        service._producer = MagicMock()
        await getattr(service, emitter)(*args)
        return json.loads(json.dumps(service._producer.send.call_args.kwargs["value"]))

    return _publish


@pytest.mark.asyncio
async def test_regression_git_delete_removes_only_the_deleted_api(published: Any) -> None:
    git, repo = _github(WEATHER | OTHERS)

    await _worker(git)._handle_event(await published("emit_api_deleted", "acme", "weather-api", "user-1"))

    assert repo.files == OTHERS
    assert repo.commits == ["Delete API weather-api"]


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type", ["api-created", "api-updated", "api-deleted"])
@pytest.mark.parametrize(
    "tenant_id",
    [None, 42, "", " ", ".", "..", "a..b", "acme/globex", "../globex", "a\\b", "acme%2F", "platform", "a" * 129],
)
async def test_regression_git_sync_rejects_invalid_tenant_before_git(event_type: str, tenant_id: Any) -> None:
    git, repo = _github(WEATHER | OTHERS)
    operation = event_type.removeprefix("api-")
    errors = _count("error", operation)
    retries = GIT_SYNC_RETRIES_TOTAL._value.get()
    event = {"type": event_type, "tenant_id": tenant_id, "payload": {"name": "weather-api"}}

    await _worker(git)._handle_event(event)

    assert repo.calls == []
    assert _count("error", operation) == errors + 1
    assert GIT_SYNC_RETRIES_TOTAL._value.get() == retries


@pytest.mark.asyncio
async def test_regression_git_delete_uses_the_folder_of_create_and_update(published: Any) -> None:
    git, repo = _github(OTHERS)
    worker = _worker(git)
    # Same keys as the events of the create and update routes: both send api_id as id and name.
    api = {"id": "weather-api", "name": "weather-api", "display_name": "Weather API", "version": "1.0.0"}

    await worker._handle_event(await published("emit_api_created", "acme", api, "user-1"))
    created = set(repo.files) - set(OTHERS)
    await worker._handle_event(await published("emit_api_updated", "acme", {**api, "version": "2.0.0"}, "user-1"))
    updated = set(repo.files) - set(OTHERS)

    assert created == updated
    assert {posixpath.commonpath(created)} == {"tenants/acme/apis/weather-api"}
    assert "2.0.0" in repo.files["tenants/acme/apis/weather-api/api.yaml"]

    await worker._handle_event(await published("emit_api_deleted", "acme", "weather-api", "user-1"))

    assert repo.files == OTHERS


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", [_github, _gitlab])
async def test_regression_git_delete_of_an_api_never_in_git_is_a_no_op(published: Any, provider: Any) -> None:
    git, repo = provider(OTHERS)
    success, error, retries = _count("success"), _count("error"), GIT_SYNC_RETRIES_TOTAL._value.get()

    await _worker(git)._handle_event(await published("emit_api_deleted", "acme", "lifecycle-only", "user-1"))

    assert len(repo.calls) == 1, "one folder lookup, no commit and no retry"
    if provider is _gitlab:
        git._gl.projects.get.assert_called_once_with(repo.id)
        repo.branches.get.assert_called_once_with(settings.git.default_branch)
    assert (_count("success"), _count("error")) == (success + 1, error)
    assert GIT_SYNC_RETRIES_TOTAL._value.get() == retries


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type", ["api-updated", "api-deleted"])
async def test_regression_git_delete_event_without_an_identifier_reaches_no_git_call(event_type: str) -> None:
    git, repo = _github(WEATHER | OTHERS)
    operation = event_type.removeprefix("api-")
    error = _count("error", operation)

    await _worker(git)._handle_event({"event_type": event_type, "tenant_id": "acme", "payload": {}})

    assert repo.calls == []
    assert repo.files == WEATHER | OTHERS
    assert _count("error", operation) == error + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("name", UNSAFE_NAMES)
@pytest.mark.parametrize("provider", [_github, _gitlab])
async def test_regression_git_delete_services_refuse_an_unsafe_api_name(provider: Any, name: str) -> None:
    git, repo = provider(WEATHER | OTHERS)

    with pytest.raises(ValueError, match="API name"):
        await git.delete_api("acme", name)
    with pytest.raises(ValueError, match="API name"):
        await git.update_api("acme", name, {"version": "2.0.0"})
    with pytest.raises(ValueError, match="API name"):
        await git.create_api("acme", {"name": name})

    assert repo.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("lookup", ["project", "branch"])
@pytest.mark.parametrize("status", [404, 403, 503])
async def test_regression_git_delete_gitlab_propagates_access_errors(lookup: str, status: int) -> None:
    git, project = _gitlab(OTHERS)
    error = gitlab.exceptions.GitlabGetError(f"{lookup} unavailable", status)
    check = git._gl.projects.get if lookup == "project" else project.branches.get
    check.side_effect = error

    with pytest.raises(gitlab.exceptions.GitlabGetError) as caught:
        await git.delete_api("acme", "weather-api")

    assert caught.value is error
    assert project.calls == ["repository_tree tenants/acme/apis/weather-api"]


@pytest.mark.asyncio
async def test_regression_git_delete_gitlab_keeps_other_lookup_errors() -> None:
    """Only a missing folder means "nothing to delete"."""
    git, project = _gitlab(OTHERS)
    project.repository_tree = MagicMock(  # type: ignore[method-assign]
        side_effect=gitlab.exceptions.GitlabGetError("403 Forbidden", 403)
    )

    with pytest.raises(gitlab.exceptions.GitlabGetError):
        await git.delete_api("acme", "weather-api")
