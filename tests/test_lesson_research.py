"""Verifiable source lookup for questionable lessons (offline library + opt-in web APIs)."""

import json
import unittest
from urllib.parse import parse_qs, urlparse

from offgrid.lesson_research import (
    DEFAULT_TIMEOUT,
    SOURCE_CROSSREF,
    SOURCE_LIBRARY,
    SOURCE_PUBMED,
    SOURCE_WIKIPEDIA,
    USER_AGENT,
    Citation,
    LessonResearcher,
    ResearchResult,
    research_lesson,
)


class StubLibrary:
    def __init__(self, hits=None, entries=None, error=None):
        self.hits = list(hits or [])
        self.entries = list(entries or [])
        self.error = error
        self.calls = []

    def downloaded(self):
        return list(self.entries)

    def search(self, query, limit=6):
        self.calls.append((query, limit))
        if self.error is not None:
            raise self.error
        return list(self.hits)[:limit]


class FakeFetcher:
    def __init__(self, routes):
        self.routes = list(routes)
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        for needle, value in self.routes:
            if needle in url:
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected URL requested: {url}")


def wiki_payload():
    return {
        "query": {
            "search": [
                {
                    "title": "Water treatment",
                    "snippet": "Boiling <span class=\"searchmatch\">water</span> kills germs.",
                    "pageid": 123,
                },
                {
                    "title": "Bleach",
                    "snippet": "Bleach is a chemical used for disinfection.",
                    "pageid": 456,
                },
            ]
        }
    }


def crossref_payload(doi="10.1000/test", title="Water treatment efficacy"):
    return {
        "message": {
            "items": [
                {
                    "DOI": doi,
                    "title": [title],
                    "author": [{"given": "Ada", "family": "Lovelace"}],
                    "issued": {"date-parts": [[2020, 5]]},
                    "container-title": ["Journal of Test"],
                    "publisher": "Test Press",
                    "URL": "https://example.org/item",
                }
            ]
        }
    }


def esearch_payload():
    return {"esearchresult": {"idlist": ["111", "222"]}}


def esummary_payload():
    return {
        "result": {
            "uids": ["111", "222"],
            "111": {
                "title": "Treatment of waterborne infection",
                "pubdate": "2021 Mar 12",
                "source": "Journal of Field Medicine",
                "authors": [{"name": "Lovelace A"}, {"name": "Hopper G"}],
            },
            "222": {
                "title": "Bleach safety review",
                "pubdate": "2019",
                "source": "Safety Journal",
                "authors": [],
            },
        }
    }


class OfflineLibraryTests(unittest.TestCase):
    def test_online_false_never_calls_fetcher_and_cites_library(self):
        fetcher = FakeFetcher([])
        library = StubLibrary(
            hits=[
                "survival/water.txt (Water Guide): Boil water for one minute [same idea: water, boil]",
                "survival/boil.txt:12: Boil water for one minute",
            ],
            entries=[
                {
                    "path": "survival/water.txt",
                    "title": "Water Guide",
                    "collection": "Offline water docs",
                    "license": "CC-BY-SA 4.0",
                },
                {
                    "path": "survival/boil.txt",
                    "title": "Boiling Notes",
                    "collection": "Offline water docs",
                    "license": "CC-BY-SA 4.0",
                },
            ],
        )
        result = research_lesson(
            "How long to boil water",
            library=library,
            online=False,
            fetcher=fetcher,
        )
        self.assertEqual(fetcher.urls, [])
        self.assertFalse(result.online)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.count, 2)
        self.assertEqual(result.queries, ["long boil water"])
        self.assertEqual(result.sources_tried, [SOURCE_LIBRARY])
        self.assertEqual(library.calls[0][1], 3)
        self.assertEqual(library.calls[0][0], "long boil water")

        first = result.citations[0]
        self.assertEqual(first.source, SOURCE_LIBRARY)
        self.assertEqual(first.title, "Water Guide")
        self.assertEqual(first.identifier, "library:survival/water.txt")
        self.assertEqual(first.url, "")
        self.assertEqual(first.excerpt, "Boil water for one minute")
        self.assertIn("offline library", first.why)
        self.assertIn("CC-BY-SA 4.0", first.why)
        self.assertIn("long boil water", first.why)
        self.assertIn("not proof", first.why)
        self.assertEqual(first.matched, "long boil water")
        self.assertGreater(first.retrieved, 0)

        second = result.citations[1]
        self.assertEqual(second.title, "Boiling Notes")
        self.assertEqual(second.identifier, "library:survival/boil.txt")
        self.assertIn("Boil water", second.excerpt)
        self.assertEqual(
            len({item.identifier for item in result.citations}), 2
        )

    def test_library_error_is_recorded_without_raising(self):
        library = StubLibrary(error=RuntimeError("library unavailable"))
        result = research_lesson("boil water", library=library)
        self.assertEqual(result.citations, [])
        self.assertTrue(
            any("library" in item and "unavailable" in item for item in result.errors)
        )

    def test_library_citation_falls_back_when_metadata_is_missing(self):
        library = StubLibrary(
            hits=["survival/guide.txt (Fallback title): Keep it dry [match]"]
        )
        result = research_lesson("keep it dry", library=library)
        self.assertEqual(result.count, 1)
        citation = result.citations[0]
        self.assertEqual(citation.identifier, "library:survival/guide.txt")
        self.assertEqual(citation.title, "Fallback title")
        self.assertIn("Local copy", citation.why)

    def test_missing_query_or_library_returns_empty_result(self):
        empty = research_lesson("the and")
        self.assertEqual(empty.citations, [])
        self.assertEqual(empty.queries, [])
        self.assertEqual(empty.errors, [])
        no_library = research_lesson("boil water")
        self.assertEqual(no_library.citations, [])
        self.assertEqual(no_library.sources_tried, [])


class OnlineResearchTests(unittest.TestCase):
    def test_wikipedia_and_crossref_parse_into_verified_citations(self):
        fetcher = FakeFetcher(
            [
                ("wikipedia.org", wiki_payload()),
                ("api.crossref.org", crossref_payload()),
            ]
        )
        result = research_lesson(
            "water treatment methods", online=True, fetcher=fetcher
        )
        self.assertTrue(result.online)
        self.assertEqual(result.errors, [])
        self.assertNotIn(SOURCE_PUBMED, result.sources_tried)
        self.assertEqual(result.sources_tried, [SOURCE_CROSSREF, SOURCE_WIKIPEDIA])
        self.assertEqual(result.count, 3)

        wiki_url = next(url for url in fetcher.urls if "wikipedia.org" in url)
        params = parse_qs(urlparse(wiki_url).query)
        self.assertEqual(params["srsearch"], ["water treatment methods"])
        self.assertEqual(params["srlimit"], ["2"])
        self.assertEqual(params["format"], ["json"])
        self.assertTrue(wiki_url.startswith("https://"))

        crossref_url = next(url for url in fetcher.urls if "api.crossref.org" in url)
        params = parse_qs(urlparse(crossref_url).query)
        self.assertEqual(params["query.bibliographic"], ["water treatment methods"])
        self.assertEqual(params["rows"], ["2"])

        by_source = {}
        for citation in result.citations:
            by_source.setdefault(citation.source, []).append(citation)
        self.assertEqual(len(by_source[SOURCE_WIKIPEDIA]), 2)
        self.assertEqual(len(by_source[SOURCE_CROSSREF]), 1)

        wiki = by_source[SOURCE_WIKIPEDIA][0]
        self.assertEqual(wiki.title, "Water treatment")
        self.assertEqual(wiki.url, "https://en.wikipedia.org/wiki/Water_treatment")
        self.assertEqual(wiki.identifier, "wikipedia:123")
        self.assertEqual(wiki.publisher, "Wikipedia")
        self.assertEqual(wiki.excerpt, "Boiling water kills germs.")
        self.assertNotIn("<span", wiki.excerpt)
        self.assertIn("encyclopedia", wiki.why)
        self.assertIn("cited references", wiki.why)
        self.assertIn("water treatment methods", wiki.why)
        self.assertEqual(wiki.matched, "water treatment methods")

        crossref = by_source[SOURCE_CROSSREF][0]
        self.assertEqual(crossref.title, "Water treatment efficacy")
        self.assertEqual(crossref.url, "https://doi.org/10.1000/test")
        self.assertEqual(crossref.identifier, "doi:10.1000/test")
        self.assertEqual(crossref.publisher, "Test Press")
        self.assertEqual(crossref.year, "2020")
        self.assertIn("Ada Lovelace", crossref.excerpt)
        self.assertIn("Journal of Test", crossref.excerpt)
        self.assertIn("DOI", crossref.why)
        self.assertIn("not proof", crossref.why)

        for citation in result.citations:
            self.assertTrue(citation.why)
            self.assertTrue(citation.identifier)
            self.assertTrue(citation.url.startswith("https://"))
            self.assertGreater(citation.retrieved, 0)

    def test_pubmed_runs_only_for_health_topics_or_health_words(self):
        routes = [
            ("wikipedia.org", wiki_payload()),
            ("api.crossref.org", crossref_payload()),
            ("esearch.fcgi", esearch_payload()),
            ("esummary.fcgi", esummary_payload()),
        ]
        plain_fetcher = FakeFetcher(routes[:2])
        plain = research_lesson(
            "alpha protocol signal", online=True, fetcher=plain_fetcher
        )
        self.assertNotIn(SOURCE_PUBMED, plain.sources_tried)
        self.assertFalse(
            any("ncbi.nlm.nih.gov" in url for url in plain_fetcher.urls)
        )

        health_fetcher = FakeFetcher(
            [
                ("wikipedia.org", wiki_payload()),
                ("api.crossref.org", crossref_payload()),
                ("esearch.fcgi", esearch_payload()),
                ("esummary.fcgi", esummary_payload()),
            ]
        )
        health = research_lesson(
            "alpha protocol signal",
            topics=["health"],
            online=True,
            fetcher=health_fetcher,
        )
        self.assertIn(SOURCE_PUBMED, health.sources_tried)
        pubmed = [c for c in health.citations if c.source == SOURCE_PUBMED]
        self.assertEqual(len(pubmed), 2)
        first = pubmed[0]
        self.assertEqual(first.title, "Treatment of waterborne infection")
        self.assertEqual(first.url, "https://pubmed.ncbi.nlm.nih.gov/111/")
        self.assertEqual(first.identifier, "pmid:111")
        self.assertEqual(first.year, "2021")
        self.assertEqual(first.publisher, "Journal of Field Medicine")
        self.assertIn("Lovelace A", first.excerpt)
        self.assertIn("PubMed", first.why)
        self.assertIn("NIH NLM", first.why)
        self.assertIn("not a verdict", first.why)
        esearch_url = next(
            url for url in health_fetcher.urls if "esearch.fcgi" in url
        )
        params = parse_qs(urlparse(esearch_url).query)
        self.assertEqual(params["db"], ["pubmed"])
        self.assertEqual(params["term"], ["alpha protocol signal"])
        self.assertEqual(params["retmax"], ["2"])
        summary_url = next(
            url for url in health_fetcher.urls if "esummary.fcgi" in url
        )
        params = parse_qs(urlparse(summary_url).query)
        self.assertEqual(params["id"], ["111,222"])

        # Health words in the lesson text also trigger PubMed.
        keyword_fetcher = FakeFetcher(
            [
                ("wikipedia.org", wiki_payload()),
                ("api.crossref.org", crossref_payload()),
                ("esearch.fcgi", esearch_payload()),
                ("esummary.fcgi", esummary_payload()),
            ]
        )
        keyword = research_lesson(
            "bleach cures infections", online=True, fetcher=keyword_fetcher
        )
        self.assertIn(SOURCE_PUBMED, keyword.sources_tried)

    def test_one_failed_source_does_not_hide_the_others(self):
        fetcher = FakeFetcher(
            [
                ("wikipedia.org", RuntimeError("wiki down")),
                ("api.crossref.org", crossref_payload()),
            ]
        )
        result = research_lesson(
            "water treatment methods", online=True, fetcher=fetcher
        )
        self.assertEqual([c.source for c in result.citations], [SOURCE_CROSSREF])
        self.assertTrue(
            any("wikipedia" in item and "wiki down" in item for item in result.errors)
        )
        self.assertIn(SOURCE_WIKIPEDIA, result.sources_tried)

    def test_malformed_payloads_are_ignored_not_fatal(self):
        fetcher = FakeFetcher(
            [
                ("wikipedia.org", {"query": {"search": "not a list"}}),
                (
                    "api.crossref.org",
                    {"message": {"items": [{"title": ["No DOI and no URL"]}, "bad"]}},
                ),
            ]
        )
        result = research_lesson(
            "water treatment methods", online=True, fetcher=fetcher
        )
        self.assertEqual(result.citations, [])
        self.assertEqual(result.errors, [])

        fetcher = FakeFetcher(
            [
                ("wikipedia.org", ["wrong top level"]),
                ("api.crossref.org", {"message": None}),
            ]
        )
        result = research_lesson(
            "water treatment methods", online=True, fetcher=fetcher
        )
        self.assertEqual(result.citations, [])
        self.assertEqual(result.errors, [])

    def test_query_sanitization_filters_stopwords_secrets_and_limits(self):
        secret = "sk-" + "abcdef1234567890" * 2
        text = (
            "The QUICK brown fox ignores-this "
            + secret
            + " "
            + " ".join(f"topic{index}" for index in range(30))
        )
        fetcher = FakeFetcher(
            [
                ("wikipedia.org", wiki_payload()),
                ("api.crossref.org", crossref_payload()),
            ]
        )
        result = research_lesson(text, online=True, fetcher=fetcher)
        self.assertEqual(len(result.queries), 1)
        query = result.queries[0]
        self.assertLessEqual(len(query), 200)
        terms = query.split()
        self.assertLessEqual(len(terms), 12)
        for term in terms:
            self.assertRegex(term, r"^[a-z0-9_]{3,}$")
            self.assertNotIn(term, {"the", "this", "and"})
        self.assertNotIn("sk-", query)
        self.assertNotIn("abcdef1234567890" * 2, query)
        self.assertNotIn("abcdef1234567890", query)
        wiki_url = next(url for url in fetcher.urls if "wikipedia.org" in url)
        params = parse_qs(urlparse(wiki_url).query)
        self.assertEqual(params["srsearch"], [query])

    def test_citations_are_deduped_and_capped(self):
        library = StubLibrary(
            hits=[
                "guides/water.txt (Water): Filter water [match]",
                "guides/fire.txt (Fire): Fire safety [match]",
                "guides/food.txt (Food): Food storage [match]",
            ]
        )
        duplicate = crossref_payload()
        duplicate["message"]["items"].append(dict(duplicate["message"]["items"][0]))
        fetcher = FakeFetcher(
            [
                ("wikipedia.org", wiki_payload()),
                ("api.crossref.org", duplicate),
            ]
        )
        result = research_lesson(
            "water filter safety", library=library, online=True, fetcher=fetcher
        )
        self.assertLessEqual(result.count, 6)
        identifiers = [c.identifier for c in result.citations]
        self.assertEqual(len(identifiers), len(set(identifiers)))
        self.assertEqual(
            identifiers.count("doi:10.1000/test"), 1
        )
        self.assertEqual(identifiers[:3], [
            "library:guides/water.txt",
            "library:guides/fire.txt",
            "library:guides/food.txt",
        ])
        self.assertEqual(result.count, 6)

    def test_result_helpers_and_json_shape(self):
        citation = Citation(
            source=SOURCE_CROSSREF,
            title="A title",
            url="https://doi.org/10.1/x",
            identifier="doi:10.1/x",
            publisher="Press",
            year="2024",
            retrieved=1.0,
            why="why text",
            excerpt="excerpt text",
            matched="query text",
        )
        result = ResearchResult(
            citations=[citation],
            queries=["query text"],
            online=True,
            errors=["crossref: failed"],
            sources_tried=[SOURCE_CROSSREF],
        )
        self.assertEqual(result.count, 1)
        payload = result.as_dict()
        encoded = json.dumps(payload)
        self.assertIn("why text", encoded)
        self.assertEqual(payload["citations"][0]["identifier"], "doi:10.1/x")
        self.assertTrue(citation.line().startswith("[crossref] A title (2024)"))
        lines = citation.lines()
        self.assertTrue(any("why:" in line for line in lines))
        self.assertTrue(any("excerpt:" in line for line in lines))
        self.assertTrue(any("source error" in line for line in result.lines()))
        empty_lines = ResearchResult().lines()
        self.assertIn("no matching sources found", empty_lines)

    def test_default_fetcher_is_not_used_when_offline_or_fake_given(self):
        calls = []

        def fake(url):
            calls.append(url)
            if "wikipedia.org" in url:
                return wiki_payload()
            if "api.crossref.org" in url:
                return crossref_payload()
            raise AssertionError(url)

        result = LessonResearcher(online=True, fetcher=fake).research(
            "water treatment methods"
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(result.count, 3)
        self.assertEqual(
            USER_AGENT, "OffGrid-lesson-research/0.1 (+https://github.com/experiencingtheview/offgrid)"
        )
        self.assertGreater(DEFAULT_TIMEOUT, 0)


if __name__ == "__main__":
    unittest.main()
