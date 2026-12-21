"""CLI tests for the FlareSolverr flags, env fallbacks, and the abort exit code."""

import argparse
import os
import unittest
from unittest.mock import patch

import cli

BASE_ARGV = ["--source", "fenrirealm"]


class CliFlagTests(unittest.TestCase):
    def test_flags_parse_into_namespace(self):
        args = cli.parse_arguments(
            BASE_ARGV
            + [
                "--flaresolverr",
                "http://example.com:8191",
                "--flaresolverr-session",
                "my-session",
            ]
        )
        self.assertEqual(args.flaresolverr, "http://example.com:8191")
        self.assertEqual(args.flaresolverr_session, "my-session")

    def test_env_vars_provide_defaults(self):
        with patch.dict(
            os.environ,
            {
                "FLARESOLVERR_URL": "http://env.example.com:8191",
                "FLARESOLVERR_SESSION": "env-session",
            },
        ):
            args = cli.parse_arguments(BASE_ARGV)
        self.assertEqual(args.flaresolverr, "http://env.example.com:8191")
        self.assertEqual(args.flaresolverr_session, "env-session")

    def test_flag_wins_over_env(self):
        with patch.dict(
            os.environ,
            {
                "FLARESOLVERR_URL": "http://env.example.com:8191",
                "FLARESOLVERR_SESSION": "env-session",
            },
        ):
            args = cli.parse_arguments(
                BASE_ARGV
                + [
                    "--flaresolverr",
                    "http://flag.example.com:8191",
                    "--flaresolverr-session",
                    "flag-session",
                ]
            )
        self.assertEqual(args.flaresolverr, "http://flag.example.com:8191")
        self.assertEqual(args.flaresolverr_session, "flag-session")

    def test_defaults_without_env_or_flags(self):
        with patch.dict(os.environ):
            os.environ.pop("FLARESOLVERR_URL", None)
            os.environ.pop("FLARESOLVERR_SESSION", None)
            args = cli.parse_arguments(BASE_ARGV)
        self.assertIsNone(args.flaresolverr)
        self.assertEqual(args.flaresolverr_session, "wndownloader")


class CliAbortExitCodeTests(unittest.TestCase):
    def test_main_maps_value_error_to_system_exit_2(self):
        args = argparse.Namespace(verbose=False)
        with patch("cli.parse_arguments", return_value=args), patch(
            "cli.scrape_novel",
            side_effect=ValueError(
                "Chapter 1 fetch failed. Aborting run; no partial EPUB was compiled."
            ),
        ):
            with self.assertRaises(SystemExit) as ctx:
                cli.main()
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
