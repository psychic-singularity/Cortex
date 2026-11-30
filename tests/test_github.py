import base64

import httpx
import pytest

from cortex.github import GitHub, GitHubError


def client(handler, sleep=lambda _: None):
    return GitHub(
        "test/cortex",
        client=httpx.Client(
            base_url="https://api.github.com", transport=httpx.MockTransport(handler)
        ),
        sleep=sleep,
    )


def test_pagination_follows_next_link_and_rejects_foreign_host():
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(
                200,
                json=[{"id": 1}],
                headers={"link": '<https://api.github.com/items?page=2>; rel="next"'},
            )
        return httpx.Response(200, json=[{"id": 2}])

    github = client(handler)
    assert list(github.pages("/items")) == [{"id": 1}, {"id": 2}]
    assert requests[0].url.params["per_page"] == "100"
    assert requests[1].url.params["page"] == "2"
    with pytest.raises(GitHubError, match="non-GitHub"):
        github.get("https://evil.example/items")
    with pytest.raises(GitHubError, match="non-GitHub"):
        github.get("https://api.github.com:8443/items")
    assert len(requests) == 2


def test_rate_limit_bounded_retry_and_transient_server_failure():
    attempts = []
    delays = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"retry-after": "3"})
        if len(attempts) == 2:
            return httpx.Response(502)
        return httpx.Response(200, json=[])

    assert client(handler, delays.append).get("/items").json() == []
    assert delays == [3, 2]
    with pytest.raises(GitHubError, match="retry job later"):
        client(lambda _: httpx.Response(429, headers={"retry-after": "3600"})).get("/items")


def test_private_repository_rejected_before_reading_content():
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"id": 1, "private": True})

    with pytest.raises(GitHubError, match="public"):
        list(client(handler).inventory(["README.md"]))
    assert seen == ["/repos/test/cortex"]


def test_complete_inventory_pins_markdown_and_preserves_pr_metadata():
    calls = []
    issue = {
        "id": 1,
        "title": "Issue",
        "body": "Evidence",
        "html_url": "https://github.com/i/1",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    pull = {**issue, "id": 2, "number": 2, "merged_at": "2026-02-01T00:00:00Z"}
    comment = {"id": 3, "body": "Comment", "html_url": "https://github.com/i/1#comment"}
    data = {
        "/repos/test/cortex": {
            "id": 123,
            "full_name": "test/cortex",
            "private": False,
            "default_branch": "main",
        },
        "/repos/test/cortex/issues": [issue, {**pull, "pull_request": {}}],
        "/repos/test/cortex/issues/comments": [comment],
        "/repos/test/cortex/pulls": [pull],
        "/repos/test/cortex/pulls/2": pull,
        "/repos/test/cortex/pulls/2/reviews": [{**comment, "id": 4, "state": "APPROVED"}],
        "/repos/test/cortex/pulls/comments": [{**comment, "id": 5}],
        "/repos/test/cortex/commits/main": {"sha": "pinned"},
        "/repos/test/cortex/contents/README.md": {
            "type": "file",
            "encoding": "base64",
            "sha": "blob",
            "content": base64.b64encode("# Cortex\n🧠".encode()).decode(),
        },
        "/repos/test/cortex/commits": [
            {"sha": "file-change", "commit": {"committer": {"date": "2025-12-01T00:00:00Z"}}}
        ],
    }

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=data[request.url.path])

    items = list(client(handler).inventory(["README.md"]))
    assert [s.kind for s in items] == [
        "issue",
        "issue_comment",
        "pull_request",
        "review",
        "review_comment",
        "markdown",
    ]
    assert items[2].raw["merged_at"] == "2026-02-01T00:00:00Z"
    assert items[-1].commit_sha == "pinned" and "🧠" in items[-1].text
    assert items[-1].source_timestamp.year == 2025
    request = next(r for r in calls if "/contents/" in r.url.path)
    assert request.url.params["ref"] == "pinned"


def test_access_failure_is_not_empty_inventory():
    with pytest.raises(GitHubError, match="404"):
        list(client(lambda _: httpx.Response(404)).inventory([]))


def test_transport_errors_retry_without_persisting_request_details():
    attempts = []
    delays = []

    def handler(request):
        attempts.append(request)
        raise httpx.ConnectError("sensitive token in transport detail", request=request)

    with pytest.raises(GitHubError, match="transport failed") as error:
        client(handler, delays.append).get("/items")
    assert "sensitive" not in str(error.value)
    assert len(attempts) == 4 and delays == [1, 2, 4]
