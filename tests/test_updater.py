import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import updater


class FakeResponse:
    def __init__(self, body=b"", text="", headers=None, status=200, url=None):
        self.body = body
        self.text = text
        self.headers = headers or {}
        self.status_code = status
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size=1):
        yield self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class UpdaterChecksumTests(unittest.TestCase):
    def test_checksum_parser_requires_valid_sha256_for_expected_exe(self):
        digest = "a" * 64
        response = FakeResponse(text=f"{digest}  {updater.EXE_NAME}\n")
        with patch.object(updater.requests, "get", return_value=response):
            self.assertEqual(updater._expected_sha("https://github.com/example/SHA256SUMS.txt"), digest)

    def test_checksum_parser_rejects_missing_asset_entry(self):
        response = FakeResponse(text=f"{'a' * 64}  other.exe\n")
        with patch.object(updater.requests, "get", return_value=response):
            with self.assertRaises(ValueError):
                updater._expected_sha("https://github.com/example/SHA256SUMS.txt")

    def test_checksum_parser_rejects_https_downgrade_redirect(self):
        response = FakeResponse(text=f"{'a' * 64}  {updater.EXE_NAME}\n", url="http://insecure.invalid/checksums")
        with patch.object(updater.requests, "get", return_value=response):
            with self.assertRaises(ValueError):
                updater._expected_sha("https://github.com/example/SHA256SUMS.txt")

    def test_checksum_parser_rejects_non_https_url(self):
        with self.assertRaises(ValueError):
            updater._expected_sha("http://example.invalid/SHA256SUMS.txt")

    def test_download_refuses_release_without_checksum(self):
        info = updater.UpdateInfo("1.2.2", "", "", "https://example.invalid/app.exe", None)
        with patch.object(updater, "current_exe", return_value=Path(tempfile.gettempdir()) / "fake.exe"):
            with self.assertRaises(ValueError):
                updater.download(info)

    def test_self_update_requires_checksum_asset(self):
        info = updater.UpdateInfo("1.2.2", "", "", "https://github.com/example/app.exe", None)
        with patch.object(updater, "is_frozen", return_value=True):
            self.assertFalse(updater.can_self_update(info))

    def test_download_rejects_https_downgrade_redirect(self):
        payload = b"test executable"
        digest = hashlib.sha256(payload).hexdigest()
        checksum_response = FakeResponse(text=f"{digest}  {updater.EXE_NAME}\n")
        binary_response = FakeResponse(body=payload, url="http://insecure.invalid/app.exe")
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "DotaChatTranslator.exe"
            with patch.object(updater, "current_exe", return_value=exe), \
                 patch.object(updater.requests, "get", side_effect=[checksum_response, binary_response]):
                with self.assertRaises(ValueError):
                    updater.download(updater.UpdateInfo(
                        "1.2.2", "", "", "https://github.com/example/app.exe",
                        "https://github.com/example/SHA256SUMS.txt", size=len(payload)))
            self.assertFalse((Path(directory) / "DotaChatTranslator.new.exe.download").exists())

    def test_download_verifies_before_publishing_file(self):
        payload = b"safe test executable payload"
        digest = hashlib.sha256(payload).hexdigest()
        checksum_response = FakeResponse(text=f"{digest}  {updater.EXE_NAME}\n")
        binary_response = FakeResponse(body=payload, headers={"Content-Length": str(len(payload))})
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "DotaChatTranslator.exe"
            with patch.object(updater, "current_exe", return_value=exe), \
                 patch.object(updater.requests, "get", side_effect=[checksum_response, binary_response]):
                result = updater.download(updater.UpdateInfo(
                    "1.2.2", "", "", "https://github.com/example/app.exe",
                    "https://github.com/example/SHA256SUMS.txt", size=len(payload)))
            self.assertEqual(result.read_bytes(), payload)
            self.assertFalse(result.with_suffix(result.suffix + ".download").exists())

    def test_download_deletes_temporary_file_on_hash_mismatch(self):
        payload = b"not the expected executable"
        checksum_response = FakeResponse(text=f"{'0' * 64}  {updater.EXE_NAME}\n")
        binary_response = FakeResponse(body=payload, headers={"Content-Length": str(len(payload))})
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "DotaChatTranslator.exe"
            with patch.object(updater, "current_exe", return_value=exe), \
                 patch.object(updater.requests, "get", side_effect=[checksum_response, binary_response]):
                with self.assertRaises(ValueError):
                    updater.download(updater.UpdateInfo(
                        "1.2.2", "", "", "https://github.com/example/app.exe",
                        "https://github.com/example/SHA256SUMS.txt", size=len(payload)))
            self.assertFalse((Path(directory) / "DotaChatTranslator.new.exe").exists())
            self.assertFalse((Path(directory) / "DotaChatTranslator.new.exe.download").exists())


if __name__ == "__main__":
    unittest.main()
