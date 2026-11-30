import base64
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote

import httpx


class GitHubError(RuntimeError):
    """Sanitized operational failure; never include request headers or response bodies."""


@dataclass(frozen=True)
class Snapshot:
    repository_id: int
    key: str
    kind: str
    url: str
    text: str
    raw: dict
    source_timestamp: datetime | None
    commit_sha: str | None = None


def timestamp(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


class GitHub:
    def __init__(
        self,
        repository: str,
        token: str = "",
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.repository = repository
        self.prefix = f"/repos/{repository}"
        self.sleep = sleep
        self.client = client or httpx.Client(
            base_url="https://api.github.com",
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2026-03-10",
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
            timeout=30,
        )

    def close(self):
        self.client.close()

    def get(self, path: str, params: dict | None = None, missing_ok: bool = False):
        # Pagination links are remote input. Never forward a credential to another origin.
        target = self.client.base_url.join(path)
        if (
            target.scheme != "https"
            or target.host != "api.github.com"
            or target.port not in (None, 443)
        ):
            raise GitHubError("Rejected non-GitHub pagination URL")
        for attempt in range(4):
            try:
                response = self.client.get(path, params=params)
            except httpx.TransportError:
                if attempt == 3:
                    raise GitHubError("GitHub transport failed after retries") from None
                self.sleep(2**attempt)
                continue
            if missing_ok and response.status_code == 404:
                return None
            limited = response.status_code == 429 or (
                response.status_code == 403
                and (
                    response.headers.get("x-ratelimit-remaining") == "0"
                    or "retry-after" in response.headers
                )
            )
            if limited or response.status_code >= 500:
                delay = float(2**attempt)
                if "retry-after" in response.headers:
                    try:
                        delay = max(delay, float(response.headers["retry-after"]))
                    except ValueError:
                        raise GitHubError("GitHub requested an unsupported retry delay") from None
                elif limited and "x-ratelimit-reset" in response.headers:
                    delay = max(delay, float(response.headers["x-ratelimit-reset"]) - time.time())
                # Long rate limits leave a durable failed job for an explicit later retry.
                if attempt == 3 or delay > 60:
                    raise GitHubError(f"GitHub HTTP {response.status_code}; retry job later")
                self.sleep(delay)
                continue
            if response.is_error:
                raise GitHubError(f"GitHub HTTP {response.status_code}; inventory incomplete")
            return response
        raise AssertionError("unreachable")

    def pages(self, path: str, params: dict | None = None) -> Iterator[dict]:
        params = {"per_page": 100, **(params or {})}
        visited = set()
        while path:
            if path in visited:
                raise GitHubError("Repeated pagination link; inventory incomplete")
            visited.add(path)
            response = self.get(path, params)
            yield from response.json()
            path = response.links.get("next", {}).get("url")
            params = None

    def public_repository(self) -> dict:
        repo = self.get(self.prefix).json()
        if repo.get("private") is not False or repo.get("visibility", "public") != "public":
            raise GitHubError("Only public repositories are supported")
        if repo["full_name"].lower() != self.repository.lower():
            raise GitHubError("Repository identity changed; configure its canonical name")
        return repo

    def inventory(self, markdown_paths: list[str]) -> Iterator[Snapshot]:
        repo = self.public_repository()
        repo_id = repo["id"]

        def discussion(kind: str, item: dict) -> Snapshot:
            body = item.get("body") or ""
            text = f"{item['title']}\n\n{body}" if "title" in item else body
            return Snapshot(
                repository_id=repo_id,
                key=f"{kind}:{item['id']}",
                kind=kind,
                url=item["html_url"],
                text=text,
                raw=item,
                source_timestamp=timestamp(
                    item.get("updated_at") or item.get("submitted_at") or item.get("created_at")
                ),
            )

        # GitHub lists PRs as issues too; discussion comments cover both kinds of threads.
        for item in self.pages(f"{self.prefix}/issues", {"state": "all"}):
            if "pull_request" not in item:
                yield discussion("issue", item)
        for item in self.pages(f"{self.prefix}/issues/comments"):
            yield discussion("issue_comment", item)
        for item in self.pages(f"{self.prefix}/pulls", {"state": "all"}):
            number = item["number"]
            detail = self.get(f"{self.prefix}/pulls/{number}").json()
            yield discussion("pull_request", detail)
            for review in self.pages(f"{self.prefix}/pulls/{number}/reviews"):
                yield discussion("review", review)
        for item in self.pages(f"{self.prefix}/pulls/comments"):
            yield discussion("review_comment", item)

        if markdown_paths:
            branch = quote(repo["default_branch"], safe="")
            head = self.get(f"{self.prefix}/commits/{branch}").json()
            sha = head["sha"]
            for path in markdown_paths:
                response = self.get(
                    f"{self.prefix}/contents/{quote(path, safe='/')}",
                    {"ref": sha},
                    missing_ok=True,
                )
                if response is None:
                    continue
                content = response.json()
                if content.get("type") != "file" or content.get("encoding") != "base64":
                    raise GitHubError("Markdown must be a regular base64 file (up to 1 MB)")
                text = base64.b64decode(content["content"]).decode("utf-8")
                history = self.get(
                    f"{self.prefix}/commits", {"sha": sha, "path": path, "per_page": 1}
                ).json()
                yield Snapshot(
                    repository_id=repo_id,
                    key=f"markdown:{path}",
                    kind="markdown",
                    url=f"https://github.com/{self.repository}/blob/{sha}/{quote(path, safe='/')}",
                    text=text,
                    raw={"content": content, "file_commit": history[0] if history else None},
                    source_timestamp=(
                        timestamp(history[0]["commit"]["committer"]["date"]) if history else None
                    ),
                    commit_sha=sha,
                )
        # Failed final visibility/identity checks prevent deletion reconciliation.
        if self.public_repository()["id"] != repo_id:
            raise GitHubError("Repository ID changed during inventory")
