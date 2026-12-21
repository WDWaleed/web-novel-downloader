"""Unit tests for the FlareSolverr client contract (transport and clock mocked)."""

import os
import unittest
from unittest.mock import MagicMock, call, patch

import requests

from flaresolverr import (
    HTTP_GRACE_SECONDS,
    MAX_ATTEMPTS,
    RETRY_BACKOFF_SECONDS,
    FlareSolverrClient,
    FlareSolverrError,
)

BASE_URL = "http://example.com:8191"
ENDPOINT = BASE_URL + "/v1"
CHAPTER_URL = "https://example.com/series/some-novel/1"
SERIES_URL = "https://example.com/series/some-novel"

FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "flaresolverr")


def load_fixture(name):
    with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as handle:
        return handle.read()


def make_response(payload, status_code=200):
    response = MagicMock()
    response.status_code = status_code
    if isinstance(payload, Exception):
        response.json.side_effect = payload
    else:
        response.json.return_value = payload
    return response


def ok_payload(html):
    return {"status": "ok", "solution": {"status": 200, "response": html}}


def calls_with_cmd(mock_post, cmd):
    return [
        recorded
        for recorded in mock_post.call_args_list
        if recorded.kwargs["json"]["cmd"] == cmd
    ]


def cmd_side_effect(**responses_by_cmd):
    queues = {cmd: list(items) for cmd, items in responses_by_cmd.items()}

    def side_effect(url, json=None, timeout=None):
        queue = queues[json["cmd"]]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    return side_effect


class FlareSolverrClientTestCase(unittest.TestCase):
    def setUp(self):
        post_patcher = patch("flaresolverr.requests.post")
        self.mock_post = post_patcher.start()
        self.addCleanup(post_patcher.stop)
        sleep_patcher = patch("flaresolverr.time.sleep")
        self.mock_sleep = sleep_patcher.start()
        self.addCleanup(sleep_patcher.stop)
        self.client = FlareSolverrClient(BASE_URL)

    def assert_fetch_error(self, *fragments):
        with self.assertRaises(FlareSolverrError) as ctx:
            self.client.fetch(CHAPTER_URL)
        message = str(ctx.exception)
        for fragment in fragments:
            self.assertIn(fragment, message)
        return message


class HappyPathTests(FlareSolverrClientTestCase):
    def test_fetch_returns_html_and_posts_expected_payload(self):
        html = load_fixture("chapter_valid.html")
        self.mock_post.return_value = make_response(ok_payload(html))

        result = self.client.fetch(CHAPTER_URL)

        self.assertEqual(result, html)
        self.mock_post.assert_called_once()
        args, kwargs = self.mock_post.call_args
        self.assertEqual(args, (ENDPOINT,))
        self.assertEqual(
            kwargs["json"],
            {
                "cmd": "request.get",
                "url": CHAPTER_URL,
                "maxTimeout": 60000,
                "session": "wndownloader",
            },
        )
        self.assertEqual(kwargs["timeout"], 60000 / 1000 + HTTP_GRACE_SECONDS)
        self.mock_sleep.assert_not_called()

    def test_named_session_and_timeout_are_sent_in_payload(self):
        client = FlareSolverrClient(BASE_URL, session_name="my-named-session")
        self.mock_post.return_value = make_response(
            ok_payload(load_fixture("chapter_valid.html"))
        )

        client.fetch(CHAPTER_URL, timeout_ms=45000)

        kwargs = self.mock_post.call_args.kwargs
        self.assertEqual(kwargs["json"]["session"], "my-named-session")
        self.assertEqual(kwargs["json"]["maxTimeout"], 45000)
        self.assertEqual(kwargs["timeout"], 45000 / 1000 + HTTP_GRACE_SECONDS)

    def test_base_url_trailing_slash_is_normalized(self):
        client = FlareSolverrClient(BASE_URL + "/")
        self.mock_post.return_value = make_response(
            ok_payload(load_fixture("chapter_valid.html"))
        )

        client.fetch(CHAPTER_URL)

        args, _ = self.mock_post.call_args
        self.assertEqual(args, (ENDPOINT,))


class ErrorPathTests(FlareSolverrClientTestCase):
    def test_transport_exception_raises_clean_error(self):
        self.mock_post.side_effect = requests.exceptions.ConnectionError(
            "connection refused"
        )
        self.assert_fetch_error("transport error", "connection refused")

    def test_error_status_with_message_raises_clean_error(self):
        self.mock_post.return_value = make_response(
            {"status": "error", "message": "challenge could not be solved"}
        )
        self.assert_fetch_error("challenge could not be solved")

    def test_solution_status_not_200_raises_clean_error(self):
        self.mock_post.return_value = make_response(
            {"status": "ok", "solution": {"status": 503, "response": "unavailable"}}
        )
        self.assert_fetch_error("solution status 503")

    def test_missing_solution_object_raises_clean_error(self):
        self.mock_post.return_value = make_response({"status": "ok"})
        self.assert_fetch_error("missing the 'solution' object")

    def test_empty_response_string_raises_clean_error(self):
        self.mock_post.return_value = make_response(
            {"status": "ok", "solution": {"status": 200, "response": ""}}
        )
        self.assert_fetch_error("carries no HTML response")

    def test_non_json_reply_raises_clean_error(self):
        self.mock_post.return_value = make_response(ValueError("no json"))
        self.assert_fetch_error("non-JSON reply")

    def test_http_status_not_200_raises_clean_error(self):
        self.mock_post.return_value = make_response(
            {"message": "upstream broke"}, status_code=500
        )
        self.assert_fetch_error("HTTP 500", "upstream broke")


class ContentValidationTests(FlareSolverrClientTestCase):
    def test_challenge_page_fixture_is_rejected_and_retried(self):
        self.mock_post.return_value = make_response(
            ok_payload(load_fixture("challenge_page.html"))
        )

        self.assert_fetch_error()

        self.assertEqual(
            len(calls_with_cmd(self.mock_post, "request.get")), MAX_ATTEMPTS
        )
        self.assertEqual(
            len(calls_with_cmd(self.mock_post, "sessions.destroy")), MAX_ATTEMPTS - 1
        )
        self.assertEqual(
            self.mock_sleep.call_args_list,
            [call(seconds) for seconds in RETRY_BACKOFF_SECONDS],
        )

    def test_reject_marker_in_large_page_is_rejected(self):
        html = (
            "<html><body><p>Verifying access</p>"
            + "<p>filler content</p>" * 100
            + "<div class=\"reader-area\">text</div></body></html>"
        )
        self.assertGreaterEqual(len(html.encode()), 1000)
        self.mock_post.return_value = make_response(ok_payload(html))

        self.assert_fetch_error("challenge marker")

    def test_tiny_html_below_min_bytes_is_rejected(self):
        html = "<html><body><div class=\"reader-area\">tiny</div></body></html>"
        self.assertLess(len(html.encode()), 1000)
        self.mock_post.return_value = make_response(ok_payload(html))

        self.assert_fetch_error("below the 1000-byte floor")

    def test_html_missing_expect_marker_is_rejected(self):
        html = "<html><body>" + "<p>filler</p>" * 200 + "</body></html>"
        self.assertGreaterEqual(len(html.encode()), 1000)
        self.assertNotIn("reader-area", html)
        self.mock_post.return_value = make_response(ok_payload(html))

        self.assert_fetch_error("missing expected marker")

    def test_valid_chapter_fixture_passes_validation(self):
        html = load_fixture("chapter_valid.html")
        self.mock_post.return_value = make_response(ok_payload(html))

        result = self.client.fetch(CHAPTER_URL)

        self.assertEqual(result, html)
        self.mock_sleep.assert_not_called()
        self.assertEqual(len(calls_with_cmd(self.mock_post, "request.get")), 1)

    def test_series_page_validation_passes_with_series_fixture(self):
        html = load_fixture("series_valid.html")
        self.mock_post.return_value = make_response(ok_payload(html))

        result = self.client.fetch(
            SERIES_URL, expect_marker="/series/", min_bytes=10_000
        )

        self.assertEqual(result, html)

    def test_series_page_validation_rejects_chapter_sized_page(self):
        html = load_fixture("chapter_valid.html")
        self.assertLess(len(html.encode()), 10_000)
        self.mock_post.return_value = make_response(ok_payload(html))

        with self.assertRaises(FlareSolverrError):
            self.client.fetch(
                SERIES_URL, expect_marker="/series/", min_bytes=10_000
            )


class BoundedRetryTests(FlareSolverrClientTestCase):
    def test_hard_cap_counters_after_max_attempts(self):
        self.mock_post.return_value = make_response(
            {"status": "error", "message": "always fails"}
        )

        message = self.assert_fetch_error(f"after {MAX_ATTEMPTS} attempts")

        self.assertIn("always fails", message)
        request_calls = calls_with_cmd(self.mock_post, "request.get")
        destroy_calls = calls_with_cmd(self.mock_post, "sessions.destroy")
        self.assertEqual(len(request_calls), 4)
        self.assertEqual(len(destroy_calls), 3)
        self.assertEqual(
            self.mock_sleep.call_args_list,
            [call(2.0), call(4.0), call(8.0)],
        )
        for recorded in request_calls:
            self.assertEqual(
                recorded.kwargs["timeout"], 60000 / 1000 + HTTP_GRACE_SECONDS
            )
        for recorded in destroy_calls:
            self.assertEqual(
                recorded.kwargs["json"],
                {"cmd": "sessions.destroy", "session": "wndownloader"},
            )
            self.assertEqual(recorded.kwargs["timeout"], HTTP_GRACE_SECONDS)

    def test_success_on_second_attempt_stops_early(self):
        html = load_fixture("chapter_valid.html")
        self.mock_post.side_effect = cmd_side_effect(
            **{
                "request.get": [
                    make_response({"status": "error", "message": "first attempt fails"}),
                    make_response(ok_payload(html)),
                ],
                "sessions.destroy": [make_response({})],
            }
        )

        result = self.client.fetch(CHAPTER_URL)

        self.assertEqual(result, html)
        self.assertEqual(len(calls_with_cmd(self.mock_post, "request.get")), 2)
        self.assertEqual(len(calls_with_cmd(self.mock_post, "sessions.destroy")), 1)
        self.mock_sleep.assert_called_once_with(2.0)

    def test_session_destroy_failure_is_best_effort(self):
        html = load_fixture("chapter_valid.html")
        self.mock_post.side_effect = cmd_side_effect(
            **{
                "request.get": [
                    make_response({"status": "error", "message": "boom"}),
                    make_response(ok_payload(html)),
                ],
                "sessions.destroy": [
                    requests.exceptions.ConnectionError("destroy failed")
                ],
            }
        )

        result = self.client.fetch(CHAPTER_URL)

        self.assertEqual(result, html)
        self.assertEqual(len(calls_with_cmd(self.mock_post, "request.get")), 2)
        self.mock_sleep.assert_called_once_with(2.0)


class RetryTaxonomyTests(FlareSolverrClientTestCase):
    def assert_capped_retryable(self, *fragments):
        with self.assertRaises(FlareSolverrError) as ctx:
            self.client.fetch(CHAPTER_URL)
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(len(calls_with_cmd(self.mock_post, "request.get")), 4)
        self.assertEqual(len(calls_with_cmd(self.mock_post, "sessions.destroy")), 3)
        self.assertEqual(
            self.mock_sleep.call_args_list, [call(2.0), call(4.0), call(8.0)]
        )
        message = str(ctx.exception)
        for fragment in fragments:
            self.assertIn(fragment, message)

    def assert_single_attempt_deterministic(self, *fragments):
        with self.assertRaises(FlareSolverrError) as ctx:
            self.client.fetch(CHAPTER_URL)
        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(len(calls_with_cmd(self.mock_post, "request.get")), 1)
        self.assertEqual(len(calls_with_cmd(self.mock_post, "sessions.destroy")), 0)
        self.mock_sleep.assert_not_called()
        message = str(ctx.exception)
        for fragment in fragments:
            self.assertIn(fragment, message)

    def test_transport_error_is_retryable_and_capped(self):
        self.mock_post.side_effect = requests.exceptions.ConnectionError(
            "connection refused"
        )
        self.assert_capped_retryable("transport error")

    def test_error_status_is_retryable_and_capped(self):
        self.mock_post.return_value = make_response(
            {"status": "error", "message": "solver busy"}
        )
        self.assert_capped_retryable("solver busy")

    def test_reject_marker_is_retryable_and_capped(self):
        html = (
            "<html><body><p>Verifying access</p>"
            + "<p>filler content</p>" * 100
            + "<div class=\"reader-area\">text</div></body></html>"
        )
        self.mock_post.return_value = make_response(ok_payload(html))
        self.assert_capped_retryable("challenge marker")

    def test_reject_markers_are_checked_before_byte_floor(self):
        self.mock_post.return_value = make_response(
            ok_payload(load_fixture("challenge_page.html"))
        )
        with self.assertRaises(FlareSolverrError) as ctx:
            self.client.fetch(CHAPTER_URL)
        self.assertTrue(ctx.exception.retryable)
        self.assertIn("challenge marker", str(ctx.exception))

    def test_below_min_bytes_is_deterministic_single_attempt(self):
        html = "<html><body><div class=\"reader-area\">tiny</div></body></html>"
        self.mock_post.return_value = make_response(ok_payload(html))
        self.assert_single_attempt_deterministic("below the 1000-byte floor")

    def test_missing_expect_marker_is_deterministic_single_attempt(self):
        html = "<html><body>" + "<p>filler</p>" * 200 + "</body></html>"
        self.mock_post.return_value = make_response(ok_payload(html))
        self.assert_single_attempt_deterministic("missing expected marker")

    def test_solution_status_not_200_is_deterministic_single_attempt(self):
        self.mock_post.return_value = make_response(
            {"status": "ok", "solution": {"status": 503, "response": "unavailable"}}
        )
        self.assert_single_attempt_deterministic("solution status 503")

    def test_solver_envelope_failures_are_deterministic_single_attempt(self):
        cases = [
            ({"status": "ok"}, "missing the 'solution' object"),
            (
                {"status": "ok", "solution": {"status": 200, "response": ""}},
                "carries no HTML response",
            ),
        ]
        for payload, fragment in cases:
            with self.subTest(fragment=fragment):
                self.mock_post.reset_mock()
                self.mock_sleep.reset_mock()
                self.mock_post.return_value = make_response(payload)
                self.assert_single_attempt_deterministic(fragment)

    def test_non_json_reply_is_deterministic_single_attempt(self):
        self.mock_post.return_value = make_response(ValueError("no json"))
        self.assert_single_attempt_deterministic("non-JSON reply")

    def test_http_error_status_is_deterministic_single_attempt(self):
        self.mock_post.return_value = make_response(
            {"message": "upstream broke"}, status_code=500
        )
        self.assert_single_attempt_deterministic("HTTP 500")


if __name__ == "__main__":
    unittest.main()
