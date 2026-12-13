from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from wechat_decrypt_tool.export_integrity import (
    IntegrityZipWriter,
    seal_entries,
    write_file_integrity_sidecars,
    write_protected_html_file,
    write_zip_integrity_sidecars,
)


class ExportIntegrityNoLeaseTest(unittest.TestCase):
    def test_seal_entries_skips_broker_by_default(self) -> None:
        with (
            patch.dict(os.environ, {}, clear=False),
            patch(
                "wechat_decrypt_tool.export_integrity.seal_export_manifest",
                side_effect=RuntimeError("wechatdb native begin export failed: lease expired (-7)"),
            ) as mock_native,
        ):
            os.environ.pop("WCE_ENABLE_NATIVE_EXPORT_SEAL", None)
            sealed = seal_entries(
                "exp_test_001",
                [{"path": "demo.json", "sha256": "0" * 64, "size": 12}],
            )
            mock_native.assert_not_called()
            self.assertEqual(sealed["authoritativeSealFormat"], "legacy")
            self.assertNotIn("nativeEnvelope", sealed)
            self.assertTrue(str(sealed.get("signature") or "").strip())

    def test_seal_entries_falls_back_when_opt_in_broker_expired(self) -> None:
        with (
            patch.dict(os.environ, {"WCE_ENABLE_NATIVE_EXPORT_SEAL": "1"}, clear=False),
            patch(
                "wechat_decrypt_tool.export_integrity.seal_export_manifest",
                side_effect=RuntimeError("wechatdb native begin export failed: lease expired (-7)"),
            ) as mock_native,
        ):
            sealed = seal_entries(
                "exp_test_002",
                [{"path": "demo.json", "sha256": "0" * 64, "size": 12}],
            )
            mock_native.assert_called_once()
            self.assertEqual(sealed["authoritativeSealFormat"], "legacy")
            self.assertNotIn("nativeEnvelope", sealed)

    def test_file_html_and_zip_exports_succeed_without_broker_lease(self) -> None:
        with (
            tempfile.TemporaryDirectory() as td,
            patch(
                "wechat_decrypt_tool.export_integrity.seal_export_manifest",
                side_effect=RuntimeError("wechatdb native begin export failed: lease expired (-7)"),
            ),
        ):
            root = Path(td)
            # 1. Plain file (JSON/TXT/Excel)
            json_file = root / "biz-demo.json"
            json_file.write_text('{"ok":true}', encoding="utf-8")
            m_path, s_path = write_file_integrity_sidecars(json_file, "exp_json")
            self.assertTrue(m_path.is_file())
            self.assertTrue(s_path.is_file())
            self.assertFalse(json_file.with_name(json_file.name + ".signature.wes").exists())

            # 2. Protected HTML file
            html_file = root / "biz-demo.html"
            doc = "<!doctype html><html><head><style>body{color:#111;}</style></head><body>ok</body></html>"
            hm_path, hs_path = write_protected_html_file(html_file, doc, "exp_html")
            self.assertTrue(html_file.is_file())
            self.assertTrue(hm_path.is_file())
            self.assertTrue(hs_path.is_file())

            # 3. ZIP archive
            zip_file = root / "chat-demo.zip"
            with zipfile.ZipFile(zip_file, "w") as zf:
                writer = IntegrityZipWriter(zf)
                writer.writestr("messages.txt", "hello")
                sealed = write_zip_integrity_sidecars(writer, "exp_zip")
            self.assertEqual(sealed["authoritativeSealFormat"], "legacy")
            self.assertTrue(zip_file.is_file())


if __name__ == "__main__":
    unittest.main()
