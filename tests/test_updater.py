"""Unit tests for the auto-updater service."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.services.updater import (
    ReleaseInfo,
    UpdaterService,
    check_for_updates_sync,
    parse_sha256_sums,
    verify_sha256,
)


class TestReleaseInfo:
    def test_create(self):
        release = ReleaseInfo(
            version="2.1.0",
            tag_name="v2.1.0",
            html_url="https://github.com/org/repo/releases/tag/v2.1.0",
            download_url="https://github.com/org/repo/releases/download/v2.1.0/NetDoctor.zip",
            body="Bug fixes",
            prerelease=False,
            published_at="2026-01-01T00:00:00Z",
        )
        assert release.version == "2.1.0"
        assert release.prerelease is False


class TestCheckForUpdatesSync:
    @patch("app.services.updater.requests.get")
    def test_no_github_repo(self, mock_get):
        from app.config import GITHUB_REPO
        # Temporarily set to None
        import app.services.updater as updater_mod
        original = updater_mod.GITHUB_REPO
        updater_mod.GITHUB_REPO = None
        try:
            result = check_for_updates_sync()
            assert result is None
        finally:
            updater_mod.GITHUB_REPO = original

    @patch("app.services.updater.requests.get")
    def test_update_available(self, mock_get):
        import app.services.updater as updater_mod
        original = updater_mod.GITHUB_REPO
        updater_mod.GITHUB_REPO = "org/repo"
        try:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "tag_name": "v99.0.0",
                "html_url": "https://github.com/org/repo/releases/tag/v99.0.0",
                "assets": [],
                "body": "Bug fixes",
                "prerelease": False,
                "published_at": "2026-01-01T00:00:00Z",
            }
            mock_get.return_value = mock_response

            result = check_for_updates_sync()
            assert result is not None
            assert result.version == "99.0.0"
            assert result.tag_name == "v99.0.0"
        finally:
            updater_mod.GITHUB_REPO = original

    @patch("app.services.updater.requests.get")
    def test_no_update_available(self, mock_get):
        import app.services.updater as updater_mod
        original = updater_mod.GITHUB_REPO
        updater_mod.GITHUB_REPO = "org/repo"
        try:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "tag_name": "v1.0.0",
                "html_url": "https://github.com/org/repo/releases/tag/v1.0.0",
                "assets": [],
                "body": "",
                "prerelease": False,
                "published_at": "2026-01-01T00:00:00Z",
            }
            mock_get.return_value = mock_response

            result = check_for_updates_sync()
            assert result is None
        finally:
            updater_mod.GITHUB_REPO = original

    @patch("app.services.updater.requests.get")
    def test_api_error(self, mock_get):
        import app.services.updater as updater_mod
        original = updater_mod.GITHUB_REPO
        updater_mod.GITHUB_REPO = "org/repo"
        try:
            mock_get.side_effect = Exception("network error")
            result = check_for_updates_sync()
            assert result is None
        finally:
            updater_mod.GITHUB_REPO = original


class TestUpdaterSha256Verification:
    def test_parse_and_verify_sha256(self):
        import hashlib

        payload = b"netdoctor-release-zip"
        digest = hashlib.sha256(payload).hexdigest()
        sums_txt = f"{'0' * 64}  NetDoctor.exe\n{digest}  NetDoctor-win64-portable.zip\n"

        assert parse_sha256_sums(sums_txt, "NetDoctor-win64-portable.zip") == digest
        assert verify_sha256(payload, digest) is True
        assert verify_sha256(b"tampered", digest) is False
        assert verify_sha256(payload, "not-hex") is False

    @patch("app.services.updater.requests.get")
    def test_download_succeeds_only_with_matching_sha256(self, mock_get, tmp_path):
        import hashlib

        payload = b"valid-zip-bytes"
        digest = hashlib.sha256(payload).hexdigest()
        target_zip = tmp_path / "NetDoctor.update.zip"

        sums_resp = MagicMock()
        sums_resp.text = f"{digest}  NetDoctor-win64-portable.zip\n"
        asset_resp = MagicMock()
        asset_resp.__enter__.return_value = asset_resp
        asset_resp.headers = {"content-length": str(len(payload))}
        asset_resp.iter_content.return_value = [payload]
        mock_get.side_effect = [sums_resp, asset_resp]

        svc = UpdaterService()
        svc._determine_target_path = lambda: str(target_zip)
        svc._release_info = ReleaseInfo(
            version="99.0.0",
            tag_name="v99.0.0",
            html_url="https://example.com",
            download_url="https://example.com/NetDoctor-win64-portable.zip",
            checksum_url="https://example.com/SHA256SUMS.txt",
            asset_name="NetDoctor-win64-portable.zip",
            body="",
            prerelease=False,
            published_at="2026-01-01T00:00:00Z",
        )

        finished = []
        errors = []
        svc.signals.download_finished.connect(finished.append)
        svc.signals.error.connect(errors.append)
        svc._perform_download()

        assert errors == []
        assert finished == [str(target_zip)]
        assert target_zip.read_bytes() == payload

    @patch("app.services.updater.requests.get")
    def test_download_rejects_mismatched_sha256(self, mock_get, tmp_path):
        target_zip = tmp_path / "NetDoctor.update.zip"
        payload = b"tampered-bytes"

        asset_resp = MagicMock()
        asset_resp.__enter__.return_value = asset_resp
        asset_resp.headers = {"content-length": str(len(payload))}
        asset_resp.iter_content.return_value = [payload]
        mock_get.return_value = asset_resp

        svc = UpdaterService()
        svc._determine_target_path = lambda: str(target_zip)
        svc._release_info = ReleaseInfo(
            version="99.0.0",
            tag_name="v99.0.0",
            html_url="https://example.com",
            download_url="https://example.com/NetDoctor-win64-portable.zip",
            expected_sha256="a" * 64,
            body="",
            prerelease=False,
            published_at="2026-01-01T00:00:00Z",
        )

        errors = []
        svc.signals.error.connect(errors.append)
        svc._perform_download()

        assert len(errors) == 1
        assert "checksum" in errors[0].lower()
        assert not target_zip.exists()

    def test_download_rejects_missing_checksum(self, tmp_path):
        target_zip = tmp_path / "NetDoctor.update.zip"
        svc = UpdaterService()
        svc._determine_target_path = lambda: str(target_zip)
        svc._release_info = ReleaseInfo(
            version="99.0.0",
            tag_name="v99.0.0",
            html_url="https://example.com",
            download_url="https://example.com/NetDoctor-win64-portable.zip",
            body="",
            prerelease=False,
            published_at="2026-01-01T00:00:00Z",
        )

        errors = []
        svc.signals.error.connect(errors.append)
        svc._perform_download()

        assert len(errors) == 1
        assert "sha-256" in errors[0].lower()
        assert not target_zip.exists()
