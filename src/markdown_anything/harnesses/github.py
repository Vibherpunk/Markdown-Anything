"""Tier 2 Site Harness for GitHub (repos, READMEs, issues, PRs, search)."""

from __future__ import annotations

import base64
import os
import urllib.parse
from typing import Any, Dict, List, Optional

from ..http_client import HttpClient
from ..models import Action, FormAction, FormField, IMDFDocument, ResolutionTier
from ..sanitize import sanitize_inline_label
from .base import HarnessError, SiteHarness


class GitHubHarness(SiteHarness):
    """Structured IMDF harness for ``github.com`` via the GitHub REST API."""

    name = "github"
    version = "1.0.0"
    description = (
        "GitHub repositories, READMEs, issues, issue threads, pull requests, and repo search."
    )
    domains = ("github.com", "www.github.com")
    capabilities = ("repo", "readme", "issues", "issue-thread", "pulls", "search")

    API_BASE = "https://api.github.com"

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _api_get(self, http_client: HttpClient, path: str) -> Any:
        url = f"{self.API_BASE}{path}"
        resp = http_client.get(url, headers=self._headers())
        if resp.status in {403, 429}:
            raise HarnessError(
                f"GitHub API rate-limited or forbidden (HTTP {resp.status}).",
                status=resp.status,
                rate_limited=True,
            )
        if resp.status >= 400:
            raise HarnessError(
                f"GitHub API returned HTTP {resp.status} for {path}.",
                status=resp.status,
            )
        try:
            return resp.json()
        except Exception as exc:
            raise HarnessError(f"Invalid JSON from GitHub API: {exc}") from exc

    def _search_form(self, default_q: str = "") -> FormAction:
        return FormAction(
            id="@f1",
            label="Search GitHub Repositories",
            action_url="https://github.com/search",
            method="GET",
            fields=[
                FormField(
                    name="q",
                    field_type="search",
                    label="Query",
                    required=True,
                    default=default_q,
                    placeholder="Search repositories...",
                )
            ],
        )

    def resolve(self, url: str, http_client: HttpClient) -> IMDFDocument:
        parsed = urllib.parse.urlparse(url)
        segments = [s for s in parsed.path.strip("/").split("/") if s]
        query = urllib.parse.parse_qs(parsed.query)

        if len(segments) >= 1 and segments[0] == "search":
            q = (query.get("q") or [""])[0]
            page = int((query.get("p") or query.get("page") or ["1"])[0])
            return self._resolve_search(url, q, page, http_client)

        if len(segments) < 2:
            raise HarnessError(f"Unsupported GitHub path: {parsed.path}")

        owner, repo = segments[0], segments[1]

        if len(segments) == 2:
            return self._resolve_repo(url, owner, repo, http_client)

        section = segments[2]
        if section == "issues":
            if len(segments) == 3:
                page = int((query.get("page") or ["1"])[0])
                state = (query.get("state") or ["open"])[0]
                return self._resolve_issues_list(url, owner, repo, state, page, http_client)
            if len(segments) >= 4 and segments[3].isdigit():
                return self._resolve_issue_thread(
                    url, owner, repo, int(segments[3]), http_client
                )

        if section == "pulls" and len(segments) == 3:
            page = int((query.get("page") or ["1"])[0])
            state = (query.get("state") or ["open"])[0]
            return self._resolve_pulls_list(url, owner, repo, state, page, http_client)

        if section == "pull" and len(segments) >= 4 and segments[3].isdigit():
            return self._resolve_pull_detail(
                url, owner, repo, int(segments[3]), http_client
            )

        raise HarnessError(f"Unsupported GitHub route: {parsed.path}")

    def _resolve_repo(
        self, url: str, owner: str, repo: str, http_client: HttpClient
    ) -> IMDFDocument:
        data = self._api_get(http_client, f"/repos/{owner}/{repo}")
        full_name = data.get("full_name", f"{owner}/{repo}")
        desc = data.get("description") or "No description provided."
        stars = data.get("stargazers_count", 0)
        forks = data.get("forks_count", 0)
        open_issues = data.get("open_issues_count", 0)
        lang = data.get("language") or "Unknown"
        license_name = (data.get("license") or {}).get("spdx_id") or "None"
        default_branch = data.get("default_branch") or "main"

        readme_md = ""
        try:
            readme_data = self._api_get(http_client, f"/repos/{owner}/{repo}/readme")
            encoded = readme_data.get("content", "")
            if encoded and readme_data.get("encoding") == "base64":
                readme_md = base64.b64decode(encoded).decode("utf-8", errors="replace")
            elif isinstance(readme_data.get("content"), str):
                readme_md = readme_data["content"]
        except HarnessError:
            readme_md = "_No README found._"

        actions = [
            Action(
                id="@a1",
                label=f"Issues ({open_issues})",
                url=f"https://github.com/{owner}/{repo}/issues",
                kind="link",
            ),
            Action(
                id="@a2",
                label="Pull Requests",
                url=f"https://github.com/{owner}/{repo}/pulls",
                kind="link",
            ),
        ]
        homepage = data.get("homepage")
        if homepage:
            actions.append(
                Action(id="@a3", label="Homepage", url=str(homepage), kind="link")
            )

        lines = [
            f"# {full_name}",
            "",
            desc,
            "",
            f"- **Stars:** {stars} | **Forks:** {forks} | **Open Issues:** {open_issues}",
            f"- **Language:** {lang} | **License:** {license_name} | **Default Branch:** `{default_branch}`",
            f"- Navigation: [Issues](@a1) | [Pull Requests](@a2)",
            "",
            "---",
            "",
            "## README",
            "",
            readme_md.strip(),
        ]
        return IMDFDocument(
            url=url,
            title=full_name,
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
            forms=[self._search_form()],
        )

    def _resolve_issues_list(
        self,
        url: str,
        owner: str,
        repo: str,
        state: str,
        page: int,
        http_client: HttpClient,
    ) -> IMDFDocument:
        items = self._api_get(
            http_client,
            f"/repos/{owner}/{repo}/issues?state={urllib.parse.quote(state)}&per_page=20&page={page}",
        )
        actions: List[Action] = [
            Action(
                id="@a1",
                label=f"Repository {owner}/{repo}",
                url=f"https://github.com/{owner}/{repo}",
                kind="link",
            )
        ]
        lines = [
            f"# Issues: {owner}/{repo} ({state}, page {page})",
            "",
            f"Back to [{owner}/{repo}](@a1)",
            "",
        ]
        idx = 2
        issue_count = 0
        for item in items:
            if "pull_request" in item:
                continue
            issue_count += 1
            num = item.get("number")
            title = sanitize_inline_label(item.get("title", ""))
            user = (item.get("user") or {}).get("login", "unknown")
            comments = item.get("comments", 0)
            labels = [lbl.get("name", "") for lbl in (item.get("labels") or [])]
            label_str = f" [{', '.join(labels)}]" if labels else ""
            aid = f"@a{idx}"
            idx += 1
            issue_url = item.get("html_url") or f"https://github.com/{owner}/{repo}/issues/{num}"
            actions.append(Action(id=aid, label=f"#{num} {title}", url=issue_url))
            lines.append(
                f"- [#{num} {title}]({aid}){label_str} — by @{user} ({comments} comments)"
            )

        if issue_count == 0:
            lines.append("_No issues found on this page._")

        if len(items) >= 20:
            next_url = f"https://github.com/{owner}/{repo}/issues?state={state}&page={page + 1}"
            actions.append(
                Action(id="@next", label=f"Page {page + 1}", url=next_url, kind="pagination")
            )
            lines.extend(["", f"[Next page](@next)"])

        return IMDFDocument(
            url=url,
            title=f"Issues · {owner}/{repo}",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
            forms=[self._search_form()],
        )

    def _resolve_issue_thread(
        self,
        url: str,
        owner: str,
        repo: str,
        number: int,
        http_client: HttpClient,
    ) -> IMDFDocument:
        issue = self._api_get(http_client, f"/repos/{owner}/{repo}/issues/{number}")
        comments = self._api_get(
            http_client, f"/repos/{owner}/{repo}/issues/{number}/comments?per_page=30"
        )
        title = sanitize_inline_label(issue.get("title", f"Issue #{number}"))
        user = (issue.get("user") or {}).get("login", "unknown")
        state = issue.get("state", "open")
        body_text = issue.get("body") or "_No description provided._"

        actions = [
            Action(
                id="@a1",
                label=f"All Issues ({owner}/{repo})",
                url=f"https://github.com/{owner}/{repo}/issues",
            ),
            Action(
                id="@a2",
                label=f"Repository {owner}/{repo}",
                url=f"https://github.com/{owner}/{repo}",
            ),
        ]
        lines = [
            f"# #{number}: {title}",
            "",
            f"- **State:** `{state}` | **Author:** @{user} | **Comments:** {len(comments)}",
            f"- Navigation: [All Issues](@a1) | [Repository](@a2)",
            "",
            body_text.strip(),
        ]
        if comments:
            lines.extend(["", "---", "", "## Comments"])
            for c in comments:
                c_user = (c.get("user") or {}).get("login", "unknown")
                c_created = c.get("created_at", "")
                c_body = (c.get("body") or "").strip()
                lines.extend(["", f"### @{c_user} ({c_created})", "", c_body])

        return IMDFDocument(
            url=url,
            title=f"#{number} {title} · {owner}/{repo}",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
        )

    def _resolve_pulls_list(
        self,
        url: str,
        owner: str,
        repo: str,
        state: str,
        page: int,
        http_client: HttpClient,
    ) -> IMDFDocument:
        pulls = self._api_get(
            http_client,
            f"/repos/{owner}/{repo}/pulls?state={urllib.parse.quote(state)}&per_page=20&page={page}",
        )
        actions: List[Action] = [
            Action(
                id="@a1",
                label=f"Repository {owner}/{repo}",
                url=f"https://github.com/{owner}/{repo}",
            )
        ]
        lines = [
            f"# Pull Requests: {owner}/{repo} ({state}, page {page})",
            "",
            f"Back to [{owner}/{repo}](@a1)",
            "",
        ]
        idx = 2
        for pr in pulls:
            num = pr.get("number")
            title = sanitize_inline_label(pr.get("title", ""))
            user = (pr.get("user") or {}).get("login", "unknown")
            draft = " [draft]" if pr.get("draft") else ""
            aid = f"@a{idx}"
            idx += 1
            pr_url = pr.get("html_url") or f"https://github.com/{owner}/{repo}/pull/{num}"
            actions.append(Action(id=aid, label=f"PR #{num} {title}", url=pr_url))
            lines.append(f"- [#{num} {title}]({aid}){draft} — by @{user}")

        if not pulls:
            lines.append("_No pull requests found._")

        if len(pulls) >= 20:
            next_url = f"https://github.com/{owner}/{repo}/pulls?state={state}&page={page + 1}"
            actions.append(
                Action(id="@next", label=f"Page {page + 1}", url=next_url, kind="pagination")
            )
            lines.extend(["", "[Next page](@next)"])

        return IMDFDocument(
            url=url,
            title=f"Pull Requests · {owner}/{repo}",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
        )

    def _resolve_pull_detail(
        self,
        url: str,
        owner: str,
        repo: str,
        number: int,
        http_client: HttpClient,
    ) -> IMDFDocument:
        pr = self._api_get(http_client, f"/repos/{owner}/{repo}/pulls/{number}")
        comments: List[Dict[str, Any]] = []
        try:
            comments = self._api_get(
                http_client, f"/repos/{owner}/{repo}/issues/{number}/comments?per_page=30"
            )
        except HarnessError:
            pass

        title = sanitize_inline_label(pr.get("title", f"PR #{number}"))
        user = (pr.get("user") or {}).get("login", "unknown")
        state = pr.get("state", "open")
        merged = pr.get("merged", False)
        additions = pr.get("additions", 0)
        deletions = pr.get("deletions", 0)
        changed_files = pr.get("changed_files", 0)
        body_text = pr.get("body") or "_No description provided._"

        actions = [
            Action(
                id="@a1",
                label=f"All Pull Requests ({owner}/{repo})",
                url=f"https://github.com/{owner}/{repo}/pulls",
            ),
            Action(
                id="@a2",
                label=f"Repository {owner}/{repo}",
                url=f"https://github.com/{owner}/{repo}",
            ),
        ]
        status_str = "merged" if merged else state
        lines = [
            f"# PR #{number}: {title}",
            "",
            f"- **State:** `{status_str}` | **Author:** @{user}",
            f"- **Diff:** +{additions} / -{deletions} across {changed_files} file(s)",
            f"- Navigation: [All Pull Requests](@a1) | [Repository](@a2)",
            "",
            body_text.strip(),
        ]
        if comments:
            lines.extend(["", "---", "", "## Discussion"])
            for c in comments:
                c_user = (c.get("user") or {}).get("login", "unknown")
                c_body = (c.get("body") or "").strip()
                lines.extend(["", f"### @{c_user}", "", c_body])

        return IMDFDocument(
            url=url,
            title=f"PR #{number} {title} · {owner}/{repo}",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
        )

    def _resolve_search(
        self, url: str, query: str, page: int, http_client: HttpClient
    ) -> IMDFDocument:
        if not query.strip():
            return IMDFDocument(
                url=url,
                title="GitHub Repository Search",
                tier=ResolutionTier.HARNESS.value,
                harness=self.name,
                status=200,
                body="# GitHub Repository Search\n\nSubmit a query using `@f1`.",
                forms=[self._search_form()],
            )

        data = self._api_get(
            http_client,
            f"/search/repositories?q={urllib.parse.quote(query)}&per_page=15&page={page}",
        )
        items = data.get("items") or []
        total = data.get("total_count", len(items))
        actions: List[Action] = []
        lines = [
            f"# GitHub Search: `{query}` ({total} results, page {page})",
            "",
        ]
        for idx, repo in enumerate(items, start=1):
            full_name = repo.get("full_name", "")
            repo_url = repo.get("html_url") or f"https://github.com/{full_name}"
            desc = sanitize_inline_label(repo.get("description") or "")
            stars = repo.get("stargazers_count", 0)
            lang = repo.get("language") or ""
            aid = f"@a{idx}"
            actions.append(Action(id=aid, label=full_name, url=repo_url))
            meta = f" ({stars}★{f', {lang}' if lang else ''})"
            lines.append(f"{idx}. [{full_name}]({aid}){meta}")
            if desc:
                lines.append(f"   {desc}")

        if len(items) >= 15:
            next_url = (
                f"https://github.com/search?q={urllib.parse.quote(query)}&p={page + 1}"
            )
            actions.append(
                Action(id="@next", label=f"Page {page + 1}", url=next_url, kind="pagination")
            )
            lines.extend(["", "[Next page](@next)"])

        return IMDFDocument(
            url=url,
            title=f"GitHub Search: {query}",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
            forms=[self._search_form(default_q=query)],
        )
