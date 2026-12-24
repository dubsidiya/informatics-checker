# -*- coding: utf-8 -*-
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from checker.version import (
    FALLBACK_VERSION,
    format_msk,
    git_short_sha,
    parse_deployed_at,
    version_info,
    version_line,
    write_deploy_info,
)


MOSCOW = ZoneInfo("Europe/Moscow")


class VersionInfoTests(unittest.TestCase):
    def setUp(self):
        git_short_sha.cache_clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text("# app\n", encoding="utf-8")
        os.utime(self.root / "app.py", (1_798_055_040, 1_798_055_040))  # 2026-12-23 19:44:00 UTC

    def tearDown(self):
        git_short_sha.cache_clear()
        self.tmp.cleanup()

    def test_moscow_format_from_utc(self):
        moment = datetime(2026, 12, 23, 19, 44, tzinfo=timezone.utc)
        self.assertEqual(format_msk(moment), "23.12.2026 22:44 МСК")

    def test_parse_iso_and_human_moscow_strings(self):
        iso = parse_deployed_at("2026-12-23T19:44:00Z")
        self.assertIsNotNone(iso)
        self.assertEqual(format_msk(iso), "23.12.2026 22:44 МСК")
        human = parse_deployed_at("23.12.2026 22:44 МСК")
        self.assertIsNotNone(human)
        self.assertEqual(human.astimezone(MOSCOW).hour, 22)

    def test_fallback_without_git_uses_dev_and_app_mtime(self):
        info = version_info(self.root, environ={})
        self.assertEqual(info["version"], FALLBACK_VERSION)
        self.assertEqual(info["commit"], "")
        self.assertEqual(info["deployed_at_msk"], "23.12.2026 22:44 МСК")
        self.assertTrue(info["deployed_at"].startswith("2026-12-23T22:44:00"))
        self.assertIn("МСК", version_line(info))
        self.assertIn(FALLBACK_VERSION, version_line(info))

    def test_git_sha_used_when_repo_present(self):
        repo = Path(__file__).resolve().parent.parent
        sha = git_short_sha(str(repo))
        if not sha:
            self.skipTest("git metadata is not available")
        info = version_info(repo, environ={})
        self.assertEqual(info["version"], sha)
        self.assertEqual(info["commit"], sha)

    def test_deploy_info_json_supplies_version_and_time(self):
        write_deploy_info(
            self.root,
            version="урок-12",
            commit="abc1234",
            deployed_at="2026-12-23T19:44:00+00:00",
        )
        info = version_info(self.root, environ={})
        self.assertEqual(info["version"], "урок-12")
        self.assertEqual(info["commit"], "abc1234")
        self.assertEqual(info["deployed_at_msk"], "23.12.2026 22:44 МСК")
        self.assertEqual(version_line(info), "Версия урок-12 · выложена 23.12.2026 22:44 МСК")

    def test_human_deployed_at_in_json_is_kept_readable(self):
        (self.root / "deploy_info.json").write_text(
            json.dumps({"version": "copy-1", "deployed_at": "23.12.2026 22:44 МСК"}, ensure_ascii=False),
            encoding="utf-8",
        )
        info = version_info(self.root, environ={})
        self.assertEqual(info["version"], "copy-1")
        self.assertEqual(info["deployed_at_msk"], "23.12.2026 22:44 МСК")

    def test_env_vars_override_file_and_fallback(self):
        write_deploy_info(
            self.root,
            version="from-file",
            commit="filecmt",
            deployed_at="2026-01-01T00:00:00+00:00",
        )
        info = version_info(
            self.root,
            environ={
                "APP_VERSION": "from-env",
                "APP_COMMIT": "envcmt",
                "APP_DEPLOYED_AT": "2026-12-23T19:44:00Z",
            },
        )
        self.assertEqual(info["version"], "from-env")
        self.assertEqual(info["commit"], "envcmt")
        self.assertEqual(info["deployed_at_msk"], "23.12.2026 22:44 МСК")

    def test_broken_deploy_info_falls_back(self):
        (self.root / "deploy_info.json").write_text("{not json", encoding="utf-8")
        info = version_info(self.root, environ={})
        self.assertEqual(info["version"], FALLBACK_VERSION)
        self.assertEqual(info["deployed_at_msk"], "23.12.2026 22:44 МСК")

    def test_unparsed_human_deploy_time_is_shown_as_written(self):
        info = version_info(
            self.root,
            environ={"APP_VERSION": "manual", "APP_DEPLOYED_AT": "вечером после урока"},
        )
        self.assertEqual(info["version"], "manual")
        self.assertEqual(info["deployed_at"], "вечером после урока")
        self.assertEqual(info["deployed_at_msk"], "вечером после урока")

    def test_git_lookup_skipped_without_git_dir(self):
        with patch("checker.version.subprocess.run") as run:
            self.assertEqual(git_short_sha(str(self.root)), "")
            run.assert_not_called()
