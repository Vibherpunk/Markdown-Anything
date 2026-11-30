"""Offline unit tests for all 4 built-in Tier 2 site harnesses."""

from __future__ import annotations

import base64
import unittest

from markdown_anything.harnesses import (
    GitHubHarness,
    HackerNewsHarness,
    HarnessError,
    SearchHarness,
    WikipediaHarness,
    unwrap_ddg_redirect,
)
from tests.fakes import FakeHttpClient


class TestGitHubHarness(unittest.TestCase):
    def setUp(self) -> None:
        self.harness = GitHubHarness()
        self.client = FakeHttpClient()

    def test_repo_and_readme(self) -> None:
        readme_b64 = base64.b64encode(b"# Markdown-Anything\n\nAgent-native web.\n").decode()
        self.client.add_json(
            "https://api.github.com/repos/Vibherpunk/Markdown-Anything",
            {
                "full_name": "Vibherpunk/Markdown-Anything",
                "description": "Making the entire web agent-native",
                "stargazers_count": 420,
                "forks_count": 35,
                "open_issues_count": 4,
                "language": "Python",
                "license": {"spdx_id": "MIT"},
                "default_branch": "main",
            },
        )
        self.client.add_json(
            "https://api.github.com/repos/Vibherpunk/Markdown-Anything/readme",
            {"encoding": "base64", "content": readme_b64},
        )
        doc = self.harness.resolve("https://github.com/Vibherpunk/Markdown-Anything", self.client)
        self.assertEqual(doc.tier, "harness")
        self.assertEqual(doc.harness, "github")
        self.assertIn("# Vibherpunk/Markdown-Anything", doc.body)
        self.assertIn("Agent-native web.", doc.body)
        self.assertEqual(doc.get_action("@a1").url, "https://github.com/Vibherpunk/Markdown-Anything/issues")
        self.assertIsNotNone(doc.get_form("@f1"))

    def test_issues_list_and_thread(self) -> None:
        self.client.add_json(
            "https://api.github.com/repos/org/proj/issues?state=open&per_page=20&page=1",
            [
                {
                    "number": 12,
                    "title": "Add IMDF spec",
                    "user": {"login": "alice"},
                    "comments": 2,
                    "labels": [{"name": "enhancement"}],
                    "html_url": "https://github.com/org/proj/issues/12",
                },
                {
                    "number": 13,
                    "title": "PR item should be filtered",
                    "user": {"login": "bob"},
                    "pull_request": {"url": "..."},
                },
            ],
        )
        doc = self.harness.resolve("https://github.com/org/proj/issues", self.client)
        self.assertIn("#12 Add IMDF spec", doc.body)
        self.assertNotIn("PR item should be filtered", doc.body)

        self.client.add_json(
            "https://api.github.com/repos/org/proj/issues/12",
            {
                "number": 12,
                "title": "Add IMDF spec",
                "state": "open",
                "user": {"login": "alice"},
                "body": "Let's formalize IMDF v1.0.",
            },
        )
        self.client.add_json(
            "https://api.github.com/repos/org/proj/issues/12/comments?per_page=30",
            [
                {
                    "user": {"login": "bob"},
                    "created_at": "2026-11-29T10:00:00Z",
                    "body": "Sounds great!",
                }
            ],
        )
        thread = self.harness.resolve("https://github.com/org/proj/issues/12", self.client)
        self.assertIn("# #12: Add IMDF spec", thread.body)
        self.assertIn("### @bob", thread.body)
        self.assertIn("Sounds great!", thread.body)

    def test_pulls_and_search(self) -> None:
        self.client.add_json(
            "https://api.github.com/repos/org/proj/pulls?state=open&per_page=20&page=1",
            [
                {
                    "number": 7,
                    "title": "Implement Tier 2 harnesses",
                    "user": {"login": "carol"},
                    "draft": False,
                    "html_url": "https://github.com/org/proj/pull/7",
                }
            ],
        )
        pulls_doc = self.harness.resolve("https://github.com/org/proj/pulls", self.client)
        self.assertIn("#7 Implement Tier 2 harnesses", pulls_doc.body)

        self.client.add_json(
            "https://api.github.com/repos/org/proj/pulls/7",
            {
                "number": 7,
                "title": "Implement Tier 2 harnesses",
                "user": {"login": "carol"},
                "state": "open",
                "merged": False,
                "additions": 120,
                "deletions": 10,
                "changed_files": 4,
                "body": "Adds 4 built-in harnesses.",
            },
        )
        self.client.add_json(
            "https://api.github.com/repos/org/proj/issues/7/comments?per_page=30",
            [],
        )
        pr_doc = self.harness.resolve("https://github.com/org/proj/pull/7", self.client)
        self.assertIn("+120 / -10 across 4 file(s)", pr_doc.body)

        self.client.add_json(
            "https://api.github.com/search/repositories?q=imdf&per_page=15&page=1",
            {
                "total_count": 1,
                "items": [
                    {
                        "full_name": "Vibherpunk/Markdown-Anything",
                        "html_url": "https://github.com/Vibherpunk/Markdown-Anything",
                        "description": "Agent-native web",
                        "stargazers_count": 420,
                        "language": "Python",
                    }
                ],
            },
        )
        search_doc = self.harness.resolve("https://github.com/search?q=imdf", self.client)
        self.assertIn("[Vibherpunk/Markdown-Anything](@a1)", search_doc.body)

    def test_rate_limit_raises_harness_error(self) -> None:
        self.client.add_json(
            "https://api.github.com/repos/org/limited",
            {"message": "API rate limit exceeded"},
            status=429,
        )
        with self.assertRaises(HarnessError) as ctx:
            self.harness.resolve("https://github.com/org/limited", self.client)
        self.assertTrue(ctx.exception.rate_limited)


class TestHackerNewsHarness(unittest.TestCase):
    def test_feed_pagination_and_nested_comments(self) -> None:
        harness = HackerNewsHarness(page_size=2, max_comments=10, max_depth=3)
        client = FakeHttpClient()
        client.add_json("https://hacker-news.firebaseio.com/v0/topstories.json", [101, 102, 103])
        client.add_json(
            "https://hacker-news.firebaseio.com/v0/item/101.json",
            {
                "id": 101,
                "title": "Markdown-Anything Launches",
                "by": "pg",
                "score": 250,
                "descendants": 2,
                "url": "https://example.com/launch",
                "kids": [201],
            },
        )
        client.add_json(
            "https://hacker-news.firebaseio.com/v0/item/102.json",
            {
                "id": 102,
                "title": "Ask HN: Agent-native web?",
                "by": "alice",
                "score": 88,
                "descendants": 5,
            },
        )
        client.add_json(
            "https://hacker-news.firebaseio.com/v0/item/201.json",
            {
                "id": 201,
                "by": "commenter1",
                "text": "Top-level comment with <p>second para",
                "kids": [202],
            },
        )
        client.add_json(
            "https://hacker-news.firebaseio.com/v0/item/202.json",
            {
                "id": 202,
                "by": "commenter2",
                "text": "Nested reply!",
            },
        )

        feed = harness.resolve("https://news.ycombinator.com/", client)
        self.assertEqual(feed.harness, "hackernews")
        self.assertIn("Markdown-Anything Launches", feed.body)
        self.assertIsNotNone(feed.get_action("@next"))
        self.assertEqual(feed.get_action("@next").url, "https://news.ycombinator.com/news?p=2")

        thread = harness.resolve("https://news.ycombinator.com/item?id=101", client)
        self.assertIn("# Markdown-Anything Launches", thread.body)
        self.assertIn("> **commenter1**:", thread.body)
        self.assertIn("> > **commenter2**:", thread.body)
        self.assertIn("> > Nested reply!", thread.body)


class TestWikipediaHarness(unittest.TestCase):
    def test_article_markdown_headings_and_search(self) -> None:
        harness = WikipediaHarness()
        client = FakeHttpClient()

        article_api = (
            "https://en.wikipedia.org/w/api.php?"
            "action=query&prop=extracts%7Cinfo%7Clinks&explaintext=1&inprop=url"
            "&pllimit=10&plnamespace=0&redirects=1&titles=Markdown&format=json"
        )
        client.add_json(
            article_api,
            {
                "query": {
                    "pages": {
                        "123": {
                            "title": "Markdown",
                            "fullurl": "https://en.wikipedia.org/wiki/Markdown",
                            "extract": "Markdown is a lightweight markup language.\n\n== History ==\nCreated in 2004.\n\n=== Variants ===\nGFM and CommonMark.",
                            "links": [{"title": "CommonMark"}],
                        }
                    }
                }
            },
        )
        doc = harness.resolve("https://en.wikipedia.org/wiki/Markdown", client)
        self.assertEqual(doc.harness, "wikipedia")
        self.assertIn("## History", doc.body)
        self.assertIn("### Variants", doc.body)
        self.assertEqual(doc.get_action("@a1").url, "https://en.wikipedia.org/wiki/CommonMark")

        search_api = (
            "https://en.wikipedia.org/w/api.php?"
            "action=query&list=search&srsearch=Markdown&srlimit=15&format=json"
        )
        client.add_json(
            search_api,
            {
                "query": {
                    "search": [
                        {
                            "title": "Markdown",
                            "snippet": "<span class='searchmatch'>Markdown</span> is a markup language.",
                        }
                    ]
                }
            },
        )
        sdoc = harness.resolve("https://en.wikipedia.org/w/index.php?search=Markdown", client)
        self.assertIn("1. [Markdown](@a1)", sdoc.body)
        self.assertIn("Markdown is a markup language.", sdoc.body)


class TestSearchHarness(unittest.TestCase):
    def test_duckduckgo_redirect_unwrapping_and_results(self) -> None:
        self.assertEqual(
            unwrap_ddg_redirect("//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fdocs&rut=abc"),
            "https://example.com/docs",
        )

        harness = SearchHarness()
        client = FakeHttpClient()
        client.add_html(
            "https://html.duckduckgo.com/html/?q=imdf+spec",
            """
            <html><body>
              <div class="result">
                <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fimdf">IMDF Specification</a>
                <a class="result__snippet">Interactive Markdown Document Format for AI agents.</a>
              </div>
              <div class="result">
                <a class="result__a" href="https://github.com/Vibherpunk/Markdown-Anything">Markdown-Anything Repo</a>
                <div class="result__snippet">Making the entire web agent-native.</div>
              </div>
            </body></html>
            """,
        )
        doc = harness.resolve("https://duckduckgo.com/?q=imdf+spec", client)
        self.assertEqual(doc.harness, "search")
        self.assertEqual(len(doc.actions), 2)
        self.assertEqual(doc.actions[0].url, "https://example.com/imdf")
        self.assertEqual(doc.actions[1].url, "https://github.com/Vibherpunk/Markdown-Anything")
        self.assertIn("1. [IMDF Specification](@a1)", doc.body)
        self.assertIn("2. [Markdown-Anything Repo](@a2)", doc.body)
        self.assertIsNotNone(doc.get_form("@f1"))

    def test_duckduckgo_http_202_falls_back_to_keyless_apis(self) -> None:
        import os
        from unittest.mock import patch

        harness = SearchHarness()
        client = FakeHttpClient()
        client.add_html(
            "https://html.duckduckgo.com/html/?q=bot+gate",
            "<html><body>Challenge</body></html>",
            status=202,
        )
        client.add_json(
            "https://api.duckduckgo.com/?q=bot+gate&format=json&no_html=1&skip_disambig=1",
            {
                "Heading": "Bot Gate",
                "AbstractURL": "https://example.com/bot-gate",
                "AbstractText": "Instant answer summary.",
            },
        )
        client.add_json(
            "https://hn.algolia.com/api/v1/search?query=bot+gate&tags=story&hitsPerPage=6",
            {
                "hits": [
                    {
                        "objectID": "999",
                        "title": "HN Story on Bot Gates",
                        "url": "https://blog.example.com/hn-story",
                        "points": 120,
                        "num_comments": 45,
                    }
                ]
            },
        )
        client.add_json(
            "https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=bot+gate&srlimit=4&format=json",
            {
                "query": {
                    "search": [
                        {"title": "CAPTCHA", "snippet": "Challenge-response test."}
                    ]
                }
            },
        )
        with patch.dict(os.environ, {"SEARXNG_URL": "", "BRAVE_API_KEY": ""}, clear=False):
            doc = harness.resolve("https://duckduckgo.com/?q=bot+gate", client)
        self.assertEqual(doc.status, 200)
        self.assertTrue(any("HTTP 202" in w for w in doc.warnings))
        self.assertEqual(len(doc.actions), 3)
        self.assertEqual(doc.actions[0].url, "https://example.com/bot-gate")
        self.assertEqual(doc.actions[1].url, "https://blog.example.com/hn-story")
        self.assertEqual(doc.actions[2].url, "https://en.wikipedia.org/wiki/CAPTCHA")

    def test_searxng_and_brave_backends(self) -> None:
        import os
        from unittest.mock import patch

        harness = SearchHarness()
        client = FakeHttpClient()
        client.add_json(
            "http://localhost:8888/search?q=imdf&format=json",
            {
                "results": [
                    {
                        "title": "IMDF Spec",
                        "url": "https://example.com/imdf",
                        "content": "SearXNG snippet",
                    }
                ]
            },
        )
        with patch.dict(
            os.environ,
            {"SEARXNG_URL": "http://localhost:8888", "BRAVE_API_KEY": ""},
            clear=False,
        ):
            sdoc = harness.resolve("https://duckduckgo.com/?q=imdf", client)
        self.assertIn("SearXNG", sdoc.body)
        self.assertEqual(sdoc.actions[0].url, "https://example.com/imdf")

        client.add_json(
            "https://api.search.brave.com/res/v1/web/search?q=imdf&count=15",
            {
                "web": {
                    "results": [
                        {
                            "title": "Brave Hit",
                            "url": "https://example.com/brave",
                            "description": "Brave snippet",
                        }
                    ]
                }
            },
        )
        with patch.dict(
            os.environ,
            {"SEARXNG_URL": "", "BRAVE_API_KEY": "test-brave-key"},
            clear=False,
        ):
            bdoc = harness.resolve("https://duckduckgo.com/?q=imdf", client)
        self.assertIn("Brave Search", bdoc.body)
        self.assertEqual(bdoc.actions[0].url, "https://example.com/brave")
        self.assertEqual(client.requests[-1]["headers"]["X-Subscription-Token"], "test-brave-key")


if __name__ == "__main__":
    unittest.main()
