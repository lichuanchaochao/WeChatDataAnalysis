from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wechat_decrypt_tool.voice_transcription import (
    VoiceTranscriptionBatchManager,
    VoiceTranscriptionConfig,
    VoiceTranscriptionService,
)


class VoiceCacheCrossModelAndPrefilterTest(unittest.TestCase):
    def _make_service(self, model: str) -> VoiceTranscriptionService:
        cfg = VoiceTranscriptionConfig(
            model=model,
            language="zh",
            device="cpu",
            compute_type="int8",
        )
        return VoiceTranscriptionService(config=cfg)

    def test_switching_model_still_reads_and_reuses_existing_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            acct = Path(td)
            medium_svc = self._make_service("medium")
            medium_svc._write_cache(
                acct,
                server_id=1001,
                source_hash="hash_1001",
                result={"text": "你好，这是中等模型转写的", "language": "zh", "duration": 2.5},
            )

            small_svc = self._make_service("small")
            # 1. Single-item cache lookup falls back to medium cache
            hit = small_svc._read_cache(acct, 1001, "hash_1001")
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit["text"], "你好，这是中等模型转写的")
            self.assertEqual(hit["model"], "medium")
            self.assertTrue(hit["cached"])

            # 2. Batch cache lookup returns medium result even when current model is small
            batch_hits = small_svc.lookup_cached_transcripts(acct, [1001, 1002])
            self.assertIn(1001, batch_hits)
            self.assertNotIn(1002, batch_hits)
            self.assertEqual(batch_hits[1001]["text"], "你好，这是中等模型转写的")
            self.assertEqual(batch_hits[1001]["model"], "medium")

            # 3. Once current model (small) also has a cache entry, current model takes priority
            small_svc._write_cache(
                acct,
                server_id=1001,
                source_hash="hash_1001",
                result={"text": "小模型的新结果", "language": "zh", "duration": 2.5},
            )
            hit2 = small_svc._read_cache(acct, 1001, "hash_1001")
            assert hit2 is not None
            self.assertEqual(hit2["text"], "小模型的新结果")
            self.assertEqual(hit2["model"], "small")

            batch_hits2 = small_svc.lookup_cached_transcripts(acct, [1001])
            self.assertEqual(batch_hits2[1001]["text"], "小模型的新结果")
            self.assertEqual(batch_hits2[1001]["model"], "small")

    def test_batch_resume_prefilters_cached_without_loading_model(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            acct = Path(td)
            medium_svc = self._make_service("medium")
            for sid in (101, 102):
                medium_svc._write_cache(
                    acct,
                    server_id=sid,
                    source_hash=f"h_{sid}",
                    result={"text": f"已转写_{sid}", "language": "zh", "duration": 1.0},
                )

            small_svc = self._make_service("small")
            transcribe_calls: list[int] = []

            def fake_transcribe(*, account_dir, server_id, force=False, **kwargs):
                transcribe_calls.append(int(server_id))
                return {"status": "success", "text": f"新转写_{server_id}", "cached": False}

            small_svc.ensure_available = lambda: None  # type: ignore[method-assign]
            small_svc.transcribe_voice = fake_transcribe  # type: ignore[method-assign]
            small_svc.configure_inference_concurrency = lambda c, **kw: c  # type: ignore[method-assign]

            mgr = VoiceTranscriptionBatchManager(service_getter=lambda: small_svc)
            with (
                patch("wechat_decrypt_tool.voice_transcription.list_voice_server_ids", return_value=[101, 102, 103]),
                patch("wechat_decrypt_tool.voice_transcription.list_native_voice_transcripts", return_value=set()),
            ):
                job = mgr.start(account="wxid_test", account_dir=acct, force=False, concurrency=1)
                # Wait for worker thread
                deadline = 50
                for _ in range(deadline):
                    cur = mgr.get(job["jobId"])
                    if cur and cur.get("status") not in {"queued", "running"}:
                        break
                    import time
                    time.sleep(0.05)
                final = mgr.get(job["jobId"])

            self.assertIsNotNone(final)
            assert final is not None
            self.assertEqual(final["status"], "done")
            self.assertEqual(final["total"], 3)
            self.assertEqual(final["completed"], 3)
            self.assertEqual(final["cached"], 2)
            self.assertEqual(final["success"], 3)
            self.assertEqual(final["failed"], 0)
            # Only the uncached server_id 103 was actually sent to transcribe_voice!
            self.assertEqual(transcribe_calls, [103])


if __name__ == "__main__":
    unittest.main()
