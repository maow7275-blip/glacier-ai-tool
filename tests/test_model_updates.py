import base64
import json
import itertools
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app


def response(data=None, status=200, content=b"", headers=None):
    result = Mock(status_code=status, content=content, headers=headers or {})
    result.text = json.dumps(data)
    result.json.return_value = data
    return result


class ModelConfigurationTests(unittest.TestCase):
    def test_image_configuration_is_complete(self):
        self.assertEqual(app.APP_VERSION, "4.2.4")
        self.assertEqual(len(app.MODEL_QUALITY), 15)
        for model, qualities in app.MODEL_QUALITY.items():
            with self.subTest(model=model):
                self.assertIn(model, app.IMAGE_MODEL_MAX_REFS)
                for ratio in app.IMAGE_MODEL_RATIOS[model]:
                    if model == "seedream-5.0-pro":
                        self.assertIn(ratio, app.SEEDREAM_SIZE_MAP)
                    else:
                        self.assertTrue(set(qualities) <= set(app.SIZE_MAP[ratio]))

    def test_flare_and_sunburst_constraints(self):
        expected = {"1:1", "16:9", "9:16", "5:4", "4:3", "3:2", "3:1", "3:4"}
        for version in ("2.5", "2.6"):
            for variant in ("flare", "sunburst"):
                model = f"gpt-image-{version}-{variant}"
                self.assertEqual(set(app.IMAGE_MODEL_RATIOS[model]), expected)
                self.assertEqual(app.IMAGE_MODEL_MAX_REFS[model], 16)
                self.assertEqual(app.IMAGE_MODEL_MAX_REF_TOTAL_BYTES[model], 25 * 1024**2)
                self.assertIn(model, app.IMAGE_MODELS_WITH_TRANSPARENT_BACKGROUND)
        self.assertEqual(app.SIZE_MAP["3:1"], {
            "1k": "1008x336", "2k": "2016x672", "4k": "3504x1168",
        })

    def test_video_configuration_is_complete(self):
        models = [model for model in app.VIDEO_MODELS if model not in app.VIDEO_MODEL_GROUPS]
        for group in app.VIDEO_MODEL_GROUPS.values():
            models.extend(group)
        expected = [
            "sd-2-fast-480", "sd-2-fast-720", "sd-2-mini-480", "sd-2-mini-720",
            "sd-2-vip-480", "sd-2-vip-720", "sd-2-vip-1080", "sd-2-vip-4k",
            "sd-2.5-480", "sd-2.5-720", "sd-2.5-1080", "sd-2.5-4k",
            "sd-2.5-flash-480", "wan-3.0-480", "wan-3.0-720",
            "sd-2.5-480-draft", "sd-2.5-1080-final",
            "sd-2.6-720", "sd-2.6-1080", "sd-2.6-4k",
            "sd-2.6-720-nv", "sd-2.6-1080-nv", "sd-2.6-4k-nv",
            "sd-2.6-flash-720", "sd-2.6-flash-1080", "sd-2.6-flash-720-fixed",
            "sd-2.6-flash-720-nv", "sd-2.6-flash-1080-nv",
            "kling-4.5-480", "kling-4.5-1080",
            "Doubao-Seedance-2.0", "Doubao-Seedance-2.0-fast", "Doubao-Seedance-2.0-mini",
            "Doubao-Seedance-2.5", "minimax-h3",
            "sd-2.5-480-nv", "sd-2.5-720-nv", "sd-2.5-1080-nv", "sd-2.5-4k-nv",
            "sd-2.5-480-fixed", "sd-2.5-480-fixed-nv",
            "happywan-480", "happywan-720", "happywan-1080",
            "happywan-480-nv", "happywan-720-nv", "happywan-1080-nv",
            "happywan-480-fixed-nv", "happywan-720-fixed-nv", "happywan-1080-fixed-nv",
        ]
        self.assertCountEqual(models, expected)
        for model in models:
            for config in (app.VIDEO_MODEL_DURATIONS, app.VIDEO_PROMPT_LIMIT,
                           app.VIDEO_MODEL_ORIENTATIONS, app.VIDEO_MODEL_MAX_IMAGES_BASE,
                           app.VIDEO_MODEL_MAX_VIDEOS, app.VIDEO_MODEL_MAX_AUDIOS):
                self.assertIn(model, config)
        for model in app.VIDEO_MODEL_SEEDANCE:
            self.assertIn(model, models)
            self.assertIn(model, app.VIDEO_MODEL_RESOLUTIONS)

    def test_sd_mini_models_match_documented_constraints(self):
        expected_models = ["sd-2-mini-480", "sd-2-mini-720"]
        expected_ratios = ["9:16", "3:4", "1:1", "4:3", "16:9", "21:9"]
        for model in expected_models:
            with self.subTest(model=model):
                self.assertIn(model, app.VIDEO_MODEL_GROUPS["sd-2 ▸"])
                self.assertEqual(app.VIDEO_MODEL_DURATIONS[model], [str(i) for i in range(4, 16)])
                self.assertEqual(app.VIDEO_PROMPT_LIMIT[model], 10000)
                self.assertEqual(app.VIDEO_MODEL_ORIENTATIONS[model], {
                    "横屏": "landscape", "竖屏": "portrait",
                })
                self.assertEqual(app.VIDEO_MODEL_RATIOS[model], expected_ratios)
                self.assertEqual(app.VIDEO_MODEL_MAX_IMAGES_BASE[model], 9)
                self.assertEqual(app.VIDEO_MODEL_MAX_VIDEOS[model], 3)
                self.assertEqual(app.VIDEO_MODEL_MAX_AUDIOS[model], 3)
                self.assertEqual(app.VIDEO_MODEL_MAX_IMAGE_TOTAL_BYTES[model], 200 * 1024 * 1024)
                self.assertEqual(app.VIDEO_MODEL_MAX_TOTAL_REFS[model], 12)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        for target in ("app.append_debug_log", "app.time.sleep", "app.requests.post", "app.requests.get"):
            mock = self.enterContext(patch(target))
            setattr(self, target.rsplit(".", 1)[-1], mock)
        self.post.side_effect = AssertionError("Unexpected API call")
        self.get.side_effect = AssertionError("Unexpected download")

    def image_worker(self, model="gpt-image-2.6-flare", **kwargs):
        worker = app.GenerateThread("test-key", model, "test prompt", "2048x2048", "2k", "png", **kwargs)
        worker._download_result = Mock(return_value=response(
            content=b"\x89PNG" + b"x" * 2048, headers={"content-type": "image/png"},
        ))
        return worker

    def collect(self, worker):
        done, errors = [], []
        worker.one_finished.connect(lambda index, data: done.append((index, data)))
        worker.error.connect(lambda index, error: errors.append((index, error)))
        return done, errors

    def test_all_images_use_documented_async_payload(self):
        for model in app.MODEL_QUALITY:
            with self.subTest(model=model):
                worker = self.image_worker(model, image_url=["https://example.com/ref.png"])
                done, errors = self.collect(worker)
                self.post.side_effect = [
                    response({"id": "task/1", "status": "queued"}, status=202),
                ]
                self.get.side_effect = [
                    response({"status": "running"}),
                    response({"status": "completed", "images": [{"url": "https://example.com/result.png"}]}),
                ]
                self.post.reset_mock()
                self.get.reset_mock()
                worker._generate_one(0)
                self.assertEqual(len(done), 1)
                self.assertFalse(errors)
                self.assertEqual(self.post.call_args_list[0].args, (app.API_URL,))
                payload = self.post.call_args_list[0].kwargs["json"]
                self.assertEqual(payload, {
                    "model": model, "prompt": "test prompt", "size": "2048x2048",
                    "reference_images": ["https://example.com/ref.png"],
                })
                self.assertEqual(self.get.call_args_list[0].args[0],
                                 "https://www.hfsyapi.cn/v1/image/query/task%2F1")
                worker._download_result.assert_called_once_with(0, "https://example.com/result.png")

    def test_image_transparency_and_no_silent_reference_trimming(self):
        refs = [f"https://example.com/{i}.png" for i in range(16)]
        worker = self.image_worker(image_url=refs, background="transparent")
        self.post.side_effect = [response({"status": "completed", "images": [{"url": "/result.png"}]})]
        worker._generate_one(0)
        self.assertEqual(self.post.call_args.kwargs["json"]["reference_images"], refs)
        self.assertEqual(self.post.call_args.kwargs["json"]["background"], "transparent")
        worker._download_result.assert_called_once_with(0, "https://www.hfsyapi.cn/result.png")

    def test_image_query_recovers_without_resubmitting(self):
        worker = self.image_worker()
        done, errors = self.collect(worker)
        self.post.side_effect = [
            response({"data": {"id": "task-1", "status": "queued"}}),
        ]
        self.get.side_effect = [
            app.requests.exceptions.ConnectionError("offline"),
            response(status=503),
            response(status=429, headers={"Retry-After": "2"}),
            response({"data": {"status": "completed", "images": [{"url": "/image.png"}]}}),
        ]
        worker._generate_one(0)
        self.assertEqual(len(done), 1)
        self.assertFalse(errors)
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(self.get.call_count, 4)

    def test_image_failed_task_reports_reason(self):
        self.post.side_effect = [response({"id": "task-1", "status": "failed", "error": {"message": "blocked"}})]
        with self.assertRaisesRegex(RuntimeError, "blocked"):
            self.image_worker()._generate_one(0)

    def test_image_completed_without_image_is_an_error(self):
        self.post.side_effect = [response({"status": "completed", "images": []})]
        with self.assertRaises(RuntimeError):
            self.image_worker()._generate_one(0)

    def test_image_missing_task_id_is_an_error(self):
        self.post.side_effect = [response({"status": "queued"})]
        with self.assertRaisesRegex(RuntimeError, "task_id"):
            self.image_worker()._generate_one(0)

    def test_image_timeout_does_not_submit_again(self):
        self.post.side_effect = [response({"status": "queued", "id": "task-1"})]
        with patch.object(app, "IMAGE_GENERATION_TIMEOUT_SECONDS", 0):
            with self.assertRaisesRegex(RuntimeError, "task-1"):
                self.image_worker()._generate_one(0)
        self.assertEqual(self.post.call_count, 1)

    def test_image_submission_error_is_not_retried(self):
        self.post.side_effect = [response(status=503)]
        worker = self.image_worker()
        done, errors = self.collect(worker)
        worker._generate_one(0)
        self.assertFalse(done)
        self.assertIn("503", errors[0][1])
        self.assertEqual(self.post.call_count, 1)

    def test_image_rate_limit_can_retry_submission(self):
        self.post.side_effect = [response(status=429), response({
            "status": "completed", "images": [{"b64_json": base64.b64encode(b"image bytes").decode()}],
        })]
        worker = self.image_worker()
        done, errors = self.collect(worker)
        worker._generate_one(0)
        self.assertEqual(done, [(0, b"image bytes")])
        self.assertFalse(errors)
        self.assertEqual(self.post.call_count, 2)

    def test_image_invalid_input_never_reaches_api(self):
        worker = self.image_worker()
        for prompt in ("", "x" * 5001):
            worker.prompt = prompt
            with self.assertRaises(ValueError):
                worker._generate_one(0)
        worker.prompt = "test"
        worker.image_url = ["https://example.com/ref.png"] * 17
        with self.assertRaises(ValueError):
            worker._generate_one(0)
        self.post.assert_not_called()

    def video_worker(self, model="sd-2.5-flash-480", ratio="9:16"):
        return app.VideoGenerateThread(
            "test-key", "test prompt", "landscape", "5", model=model, sd_ratio=ratio,
            image_url=["https://example.com/image.png"],
            video_refs=["https://example.com/reference.mp4"],
            audio_refs=["https://example.com/audio.mp3"],
        )

    def test_flash_payload_and_documented_video_result(self):
        self.post.side_effect = [response({"id": "video/1", "status": "IN_PROGRESS"}, status=201)]
        self.get.side_effect = [
            response({"success": True, "data": {"status": "completed", "result_url": "https://example.com/video.mp4"}}),
            response(content=b"video bytes"),
        ]
        worker = self.video_worker()
        done, errors = self.collect(worker)
        worker._generate_one(0)
        self.assertEqual(done, [(0, b"video bytes")])
        self.assertFalse(errors)
        payload = self.post.call_args_list[0].kwargs["json"]
        self.assertEqual(payload["orientation"], "landscape")
        self.assertNotIn("content", payload)
        self.assertEqual(payload["ratio"], "9:16")
        self.assertEqual(len(payload["images"]), 1)
        self.assertEqual(len(payload["videos"]), 1)
        self.assertEqual(len(payload["audios"]), 1)
        self.assertEqual(self.get.call_args_list[0].args[0],
                         "https://www.hfsyapi.cn/v1/video/query/video%2F1")
        self.assertEqual(self.get.call_args_list[1].args[0], "https://example.com/video.mp4")
        self.assertNotIn("headers", self.get.call_args_list[1].kwargs)

    def test_kling_text_and_frame_requests_use_separate_fields(self):
        for frames in (False, True):
            with self.subTest(frames=frames):
                self.get.side_effect = [
                    response({"data": {"status": "completed", "video_url": "https://example.com/video.mp4"}}),
                    response(content=b"video"),
                ]
                self.post.side_effect = [response({"id": "job"})]
                worker = self.video_worker("kling-4.5-480" if frames else "kling-4.5-1080")
                if frames:
                    worker.start_image_url = "https://example.com/start.png"
                    worker.end_image_url = "https://example.com/end.png"
                worker._generate_one(0)
                payload = {"model": worker.model, "prompt": "test prompt", "duration": 5}
                if frames:
                    payload.update(start_image_url=worker.start_image_url, end_image_url=worker.end_image_url)
                else:
                    payload.update(function_mode="prompt", resolution="1080p", ratio="9:16")
                self.assertEqual(self.post.call_args.kwargs["json"], payload)

    def test_draft_handles_reference_fields_query_and_authenticated_download(self):
        self.post.side_effect = [response({"id": "gateway/job"})]
        self.get.side_effect = [
            response({"success": True, "data": {
                "status": "completed", "video_url": "/v1/video/content?id=gateway%2Fjob",
                "draft_task_id": "provider-draft", "duration": 6, "draft_expires_at": 1997220800,
            }}),
            response(content=b"video"),
        ]
        worker = self.video_worker(app.VIDEO_DRAFT_MODEL)
        worker._generate_one(0)
        self.assertEqual(self.post.call_args.kwargs["json"], {
            "model": app.VIDEO_DRAFT_MODEL, "prompt": "test prompt", "duration": 5, "ratio": "9:16",
            "image_urls": ["https://example.com/image.png"],
            "video_urls": ["https://example.com/reference.mp4"],
            "audio_urls": ["https://example.com/audio.mp3"],
        })
        self.assertEqual(self.get.call_args_list[0].args[0], app.VIDEO_QUERY_URL + "?id=gateway%2Fjob")
        download = self.get.call_args_list[1]
        self.assertEqual(download.args[0], "https://www.hfsyapi.cn/v1/video/content?id=gateway%2Fjob")
        self.assertEqual(download.kwargs["headers"], {"Authorization": "Bearer test-key"})
        self.assertEqual(worker.drafts[0], {
            "draft_task_id": "provider-draft", "duration": 6, "draft_expires_at": 1997220800,
        })

    def test_sample_finalization_sends_only_draft_fields_and_never_reposts(self):
        self.post.side_effect = [response({"message": "busy"}, status=503)]
        worker = self.video_worker(app.VIDEO_FINAL_MODEL)
        worker.draft_task_id = "provider-draft"
        _, errors = self.collect(worker)
        worker._generate_one(0)
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.kwargs["json"], {
            "model": app.VIDEO_FINAL_MODEL, "draft_task_id": "provider-draft", "duration": 5,
        })
        self.assertIn("503", errors[0][1])
        self.get.assert_not_called()

    def test_existing_video_orientation_and_result_compatibility(self):
        self.post.side_effect = [response({"id": "video-1"})]
        self.get.side_effect = [
            response({"data": {"status": "completed", "video_url": "https://example.com/video.mp4"}}),
            response(content=b"video bytes"),
        ]
        worker = self.video_worker("sd-2.5-720")
        worker.sd_size = "large"
        worker._generate_one(0)
        self.assertEqual(self.post.call_args_list[0].kwargs["json"]["orientation"], "landscape")
        self.assertEqual(self.post.call_args_list[0].kwargs["json"]["size"], "large")

    def test_happywan_uses_ratio_and_multimodal_references(self):
        self.post.side_effect = [response({"id": "happywan-1"})]
        self.get.side_effect = [
            response({"data": {"status": "completed", "result_url": "https://example.com/video.mp4"}}),
            response(content=b"video bytes"),
        ]
        worker = self.video_worker("happywan-720")
        worker.duration = "45"
        done, errors = self.collect(worker)
        worker._generate_one(0)
        self.assertEqual(done, [(0, b"video bytes")])
        self.assertFalse(errors)
        self.assertEqual(self.post.call_args.kwargs["json"], {
            "model": "happywan-720", "prompt": "test prompt", "ratio": "9:16", "duration": 45,
            "images": ["https://example.com/image.png"],
            "videos": ["https://example.com/reference.mp4"],
            "audios": ["https://example.com/audio.mp3"],
        })

    def test_keyframe_payload_uses_frame_urls_without_aspect_or_reference_fields(self):
        self.post.side_effect = [response({"id": "keyframe-1"})]
        self.get.side_effect = [
            response({"data": {"status": "completed", "result_url": "https://example.com/video.mp4"}}),
            response(content=b"video bytes"),
        ]
        worker = self.video_worker("sd-2.5-4k-nv")
        worker.start_image_url = "https://example.com/start.png"
        worker.end_image_url = "https://example.com/end.png"
        worker._generate_one(0)
        self.assertEqual(self.post.call_args.kwargs["json"], {
            "model": "sd-2.5-4k-nv", "prompt": "test prompt", "duration": 5, "watermark": False,
            "start_image_url": "https://example.com/start.png", "end_image_url": "https://example.com/end.png",
        })

    def test_seedance_uses_documented_content_payload(self):
        self.post.side_effect = [response(status=429), response({"id": "seedance-1", "status": "IN_PROGRESS"}, status=202)]
        self.get.side_effect = [
            response({"success": True, "data": {"status": "completed", "video_url": "https://example.com/video.mp4"}}),
            response(content=b"video bytes"),
        ]
        worker = self.video_worker("Doubao-Seedance-2.0")
        worker.prompt = "@image1, @video1, @audio1"
        worker.generate_audio = False
        worker._generate_one(0)

        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload, {
            "model": "Doubao-Seedance-2.0",
            "content": [
                {"type": "text", "text": "@图片1, @视频1, @音频1"},
                {"type": "image_url", "image_url": {"url": "https://example.com/image.png"},
                 "role": "reference_image"},
                {"type": "video_url", "video_url": {"url": "https://example.com/reference.mp4"},
                 "role": "reference_video"},
                {"type": "audio_url", "audio_url": {"url": "https://example.com/audio.mp3"},
                 "role": "reference_audio"},
            ],
            "resolution": "720p", "ratio": "9:16", "duration": 5, "generate_audio": False,
        })
        self.assertEqual(self.get.call_args_list[0].args[0],
                         "https://www.hfsyapi.cn/v1/video/query/seedance-1")
        first, retry = self.post.call_args_list
        self.assertTrue(first.kwargs["headers"]["Idempotency-Key"])
        self.assertEqual(first.kwargs["headers"]["Idempotency-Key"], retry.kwargs["headers"]["Idempotency-Key"])
        self.assertNotIn("headers", self.get.call_args_list[-1].kwargs)

    def test_sd_mini_request_payload_uses_selected_model(self):
        for model in ("sd-2-mini-480", "sd-2-mini-720"):
            with self.subTest(model=model):
                self.post.side_effect = [response({"id": "video-1"})]
                self.get.side_effect = [
                    response({"data": {"status": "completed", "result_url": "https://example.com/video.mp4"}}),
                    response(content=b"video bytes"),
                ]
                self.post.reset_mock()
                self.get.reset_mock()
                worker = self.video_worker(model)
                worker.sd_size = "large"
                worker._generate_one(0)

                self.assertEqual(self.post.call_args.kwargs["json"], {
                    "model": model, "prompt": "test prompt", "duration": 5, "watermark": False,
                    "orientation": "landscape", "size": "large", "ratio": "9:16",
                    "images": ["https://example.com/image.png"],
                    "videos": ["https://example.com/reference.mp4"],
                    "audios": ["https://example.com/audio.mp3"],
                })

    def test_video_success_status_aliases_are_terminal(self):
        for status in ("succeeded", "complete"):
            with self.subTest(status=status):
                self.post.side_effect = [response({"id": "video-1"})]
                self.get.side_effect = [
                    response({"status": status, "video_url": "https://example.com/video.mp4"}),
                    response(content=b"video bytes"),
                ]
                self.post.reset_mock()
                self.get.reset_mock()
                worker = self.video_worker()
                done, errors = self.collect(worker)
                worker._generate_one(0)
                self.assertEqual(done, [(0, b"video bytes")])
                self.assertFalse(errors)

    def test_video_failure_reason_is_preserved(self):
        self.post.side_effect = [response({"id": "video-1"})]
        self.get.side_effect = [
            response({"data": {"status": "failed", "fail_reason": "moderation"}}),
        ]
        worker = self.video_worker()
        done, errors = self.collect(worker)
        worker._generate_one(0)
        self.assertFalse(done)
        self.assertIn("moderation", errors[0][1])
        self.get.assert_called_once_with(
            "https://www.hfsyapi.cn/v1/video/query/video-1",
            headers={"Authorization": "Bearer test-key", "Content-Type": "application/json"},
            timeout=(10, 30),
        )

    def test_video_permanent_query_error_stops_polling(self):
        for status in (401, 403, 404, 405):
            with self.subTest(status=status):
                self.post.side_effect = [response({"id": "existing-video"})]
                self.get.side_effect = [response({"error": {"message": "Invalid URL"}}, status=status)]
                self.post.reset_mock()
                self.get.reset_mock()
                worker = self.video_worker()
                done, errors = self.collect(worker)
                with patch.object(app.time, "monotonic", side_effect=itertools.count()), \
                     patch.object(app, "VIDEO_GENERATION_TIMEOUT_SECONDS", 10):
                    worker._generate_one(0)
                self.assertFalse(done)
                self.assertEqual(len(errors), 1)
                self.assertIn(str(status), errors[0][1])
                self.assertIn("existing-video", errors[0][1])
                self.assertEqual(self.post.call_count, 1)
                self.assertEqual(self.get.call_count, 1)

    def test_video_transient_query_error_recovers_on_same_task(self):
        self.post.side_effect = [response({"id": "existing-video"})]
        self.get.side_effect = [
            app.requests.exceptions.ConnectionError("offline"),
            response(status=503),
            response(status=429, headers={"Retry-After": "2"}),
            response({"data": {"status": "completed", "video_url": "https://example.com/video.mp4"}}),
            response(content=b"video bytes"),
        ]
        worker = self.video_worker()
        done, errors = self.collect(worker)
        worker._generate_one(0)
        self.assertEqual(done, [(0, b"video bytes")])
        self.assertFalse(errors)
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(self.get.call_count, 5)
        for call in self.get.call_args_list[:-1]:
            self.assertEqual(call.args[0], "https://www.hfsyapi.cn/v1/video/query/existing-video")


class ModelInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = app.QApplication.instance() or app.QApplication([])

    def setUp(self):
        self.enterContext(patch.object(app.MainWindow, "refresh_balance"))
        self.enterContext(patch.object(app, "load_history", return_value=[]))
        self.enterContext(patch.object(app, "ensure_history_dir"))
        self.enterContext(patch.object(app, "load_ui_settings", return_value=dict(app.DEFAULT_UI_SETTINGS)))
        self.enterContext(patch.object(app, "save_ui_settings"))
        self.warning = self.enterContext(patch.object(app.QMessageBox, "warning"))
        self.post = self.enterContext(patch.object(app.requests, "post", side_effect=AssertionError("Unexpected API call")))
        self.get = self.enterContext(patch.object(app.requests, "get", side_effect=AssertionError("Unexpected API call")))
        self.window = app.MainWindow("test-key")
        self.addCleanup(self.window.deleteLater)
        self.window.scheduler.enqueue = Mock(return_value=True)

    def select_video(self, model):
        self.window.video_model_combo._select_model(model)

    def test_every_image_model_updates_controls(self):
        self.assertEqual(self.window.model_combo.model_groups, app.IMAGE_MODEL_GROUPS)
        self.assertEqual(
            [self.window.model_combo.itemText(i) for i in range(self.window.model_combo.count())],
            ["gpt-image-2 ▸", "gpt-image-2", "gpt-image-2.5 ▸", "gpt-image-2.6 ▸",
             "gemini-image ▸", "nano-banana ▸", "seedream-5.0-pro"],
        )
        for model, qualities in app.MODEL_QUALITY.items():
            with self.subTest(model=model):
                self.window.model_combo._select_model(model)
                self.assertEqual(self.window.quality_combo.count(), len(qualities))
                self.assertEqual(self.window.size_combo.count(), len(app.IMAGE_MODEL_RATIOS[model]))
                self.assertEqual(self.window.background_combo.isHidden(),
                                 model not in app.IMAGE_MODELS_WITH_TRANSPARENT_BACKGROUND)

    def test_image_task_uses_unified_pixel_sizes(self):
        self.window.model_combo._select_model("gemini-3-pro-image-preview")
        self.window.size_combo.setCurrentText("16:9")
        self.window.quality_combo.setCurrentText("4k")
        self.window.prompt_input.setPlainText("test")
        self.window.on_generate()
        task = self.window.scheduler.enqueue.call_args.args[0]
        self.assertEqual(task.params["size"], "3840x2160")
        self.assertNotIn("response_format", task.params)
        self.warning.assert_not_called()

    def test_image_prompt_and_reference_limits_block_enqueue(self):
        self.window.prompt_input.setPlainText("x" * 5001)
        self.window.on_generate()
        self.window.prompt_input.setPlainText("test")
        self.window.model_combo._select_model("nano-banana-2.1")
        self.window.img_ref_url.setText(" ".join(f"https://example.com/{i}.png" for i in range(5)))
        self.window.on_generate()
        self.assertEqual(self.warning.call_count, 2)
        self.window.scheduler.enqueue.assert_not_called()

    def test_seedance_and_existing_video_control_switches(self):
        self.select_video("Doubao-Seedance-2.5")
        self.assertTrue(self.window.video_size_combo.isHidden())
        self.assertTrue(self.window.video_orientation_label.isHidden())
        self.assertFalse(self.window.vid_ratio_combo.isHidden())
        self.assertFalse(self.window.vid_video_ref_card.isHidden())
        sizes = self.window.vid_size_combo
        self.assertEqual([sizes.itemText(i) for i in range(sizes.count())], ["480p", "720p", "1080p"])
        self.assertEqual(sizes.currentText(), "720p")
        self.assertFalse(self.window.video_generate_audio_checkbox.isHidden())
        self.select_video("sd-2.5-720")
        self.assertFalse(self.window.video_size_combo.isHidden())
        self.assertFalse(self.window.vid_size_combo.isHidden())
        self.assertEqual([sizes.itemText(i) for i in range(sizes.count())], ["自适应", "large", "small"])
        self.assertTrue(self.window.video_generate_audio_checkbox.isHidden())
        self.select_video("wan-3.0-720")
        self.assertFalse(self.window.vid_video_ref_card.isHidden())
        self.assertEqual(self.window._current_max_videos(), 5)
        self.assertFalse(self.window.vid_audio_ref_card.isHidden())

    def test_sd_mini_models_accept_full_reference_quota_and_require_image_for_video(self):
        for model in ("sd-2-mini-480", "sd-2-mini-720"):
            with self.subTest(model=model):
                self.select_video(model)
                self.window.video_prompt_input.setPlainText("test")
                self.assertEqual(
                    [self.window.video_duration_combo.itemText(i)
                     for i in range(self.window.video_duration_combo.count())],
                    [str(i) for i in range(4, 16)],
                )
                self.assertIn("21:9", [
                    self.window.vid_ratio_combo.itemText(i)
                    for i in range(self.window.vid_ratio_combo.count())
                ])

                self.window._vid_img_ref_data_list = [
                    {"url": f"https://example.com/image-{i}.png"} for i in range(6)
                ]
                self.window._vid_video_ref_url_list = [
                    f"https://example.com/video-{i}.mp4" for i in range(3)
                ]
                self.window._vid_audio_ref_url_list = [
                    f"https://example.com/audio-{i}.mp3" for i in range(3)
                ]
                self.window.on_generate_video()
                task = self.window.scheduler.enqueue.call_args.args[0]
                self.assertEqual(task.params["model"], model)
                self.assertEqual(len(task.params["image_url"]), 6)
                self.assertEqual(len(task.params["video_refs"]), 3)
                self.assertEqual(len(task.params["audio_refs"]), 3)

                self.window.scheduler.enqueue.reset_mock()
                self.window._vid_img_ref_data_list.append({"url": "https://example.com/extra.png"})
                self.window.on_generate_video()
                self.assertIn("12", self.warning.call_args.args[-1])
                self.window.scheduler.enqueue.assert_not_called()
                self.warning.reset_mock()
                self.window._vid_img_ref_data_list = []
                self.window._vid_video_ref_url_list = ["https://example.com/video.mp4"]
                self.window._vid_audio_ref_url_list = []
                self.window.on_generate_video()
                self.warning.assert_called_once()
                self.assertIn("至少需要 1 张参考图片", self.warning.call_args.args[-1])
                self.window.scheduler.enqueue.assert_not_called()

    def test_reference_preview_and_mentions_use_matching_tokens(self):
        self.select_video("sd-2.5-720")
        self.window._vid_img_ref_data_list = [{"url": "https://example.com/1.png", "bytes": b"invalid"}]
        self.window._vid_video_ref_url_list = ["https://example.com/video.mp4"]
        self.window._vid_audio_ref_url_list = ["https://example.com/audio.mp3"]
        self.window._refresh_vid_img_ref_preview()
        self.window._refresh_vid_video_ref_list()
        self.window._refresh_vid_audio_ref_list()
        self.assertEqual(self.window._mention_candidates(), ["image1", "video1", "audio1"])
        buttons = self.window.vid_img_ref_preview_layout.itemAt(0).widget().findChildren(app.QPushButton)
        self.assertTrue(any("@image1" in button.text() for button in buttons))

    def test_flash_reference_quota_and_models_without_video_input(self):
        self.window.video_prompt_input.setPlainText("test")
        for model in ("sd-2.5-flash-480", "sd-2.6-flash-720", "sd-2.6-flash-720-fixed"):
            with self.subTest(model=model):
                self.select_video(model)
                self.window._vid_img_ref_data_list = [{"url": "https://example.com/ref.png"}] * 10
                self.window._vid_video_ref_url_list = ["https://example.com/ref.mp4"] * 5
                self.window._vid_audio_ref_url_list = ["https://example.com/ref.mp3"] * 5
                self.window.scheduler.enqueue.reset_mock()
                self.window.on_generate_video()
                self.window.scheduler.enqueue.assert_called_once()
                self.window._vid_video_ref_url_list.append("https://example.com/extra.mp4")
                self.window.on_generate_video()
                self.window.scheduler.enqueue.assert_called_once()
                self.assertIn("5", self.warning.call_args.args[-1])
        for model in ("sd-2.5-480-nv", "sd-2.5-480-fixed-nv", "sd-2.5-4k-nv",
                      "happywan-480-nv", "happywan-1080-fixed-nv", "sd-2.6-flash-1080-nv",
                      "sd-2.6-4k-nv"):
            with self.subTest(model=model):
                self.select_video(model)
                self.assertTrue(self.window.vid_video_ref_card.isHidden())
                self.assertEqual(self.window._vid_video_ref_url_list, [])
                self.assertEqual(self.window._current_max_videos(), 0)
        for model, max_videos in (("sd-2-vip-1080", 3), ("sd-2-vip-4k", 3), ("sd-2.5-4k", 10)):
            with self.subTest(model=model):
                self.select_video(model)
                self.assertFalse(self.window.vid_video_ref_card.isHidden())
                self.assertEqual(self.window._current_max_videos(), max_videos)

    def test_completed_sample_populates_final_form_without_submitting(self):
        self.select_video(app.VIDEO_FINAL_MODEL)
        self.window.on_generate_video()
        self.window.scheduler.enqueue.assert_not_called()
        self.assertTrue(self.window.video_prompt_card.isHidden())
        self.assertTrue(self.window.vid_img_ref_card.isHidden())
        self.window._open_video_draft({
            "draft_task_id": "provider-draft", "duration": 6, "draft_expires_at": 1997220800,
        })
        self.window.scheduler.enqueue.assert_not_called()
        self.window.on_generate_video()
        task = self.window.scheduler.enqueue.call_args.args[0]
        self.assertEqual(task.params["model"], app.VIDEO_FINAL_MODEL)
        self.assertEqual(task.params["draft_task_id"], "provider-draft")
        self.assertEqual(task.params["duration"], "6")

    def test_happywan_controls_and_combined_quota(self):
        self.select_video("happywan-1080")
        self.window.video_prompt_input.setPlainText("test")
        self.assertTrue(self.window.video_orientation_label.isHidden())
        self.assertFalse(self.window.vid_ratio_combo.isHidden())
        self.assertFalse(self.window.vid_keyframe_card.isHidden())
        self.assertEqual(self.window._current_max_images(), 50)
        self.assertEqual(self.window._current_max_videos(), 10)
        self.assertEqual(self.window._current_max_audios(), 10)
        self.window.video_duration_combo.setCurrentText("45")
        self.window._vid_img_ref_data_list = [{"url": "https://example.com/image.png"}] * 40
        self.window._vid_video_ref_url_list = ["https://example.com/ref.mp4"] * 10
        self.window.on_generate_video()
        task = self.window.scheduler.enqueue.call_args.args[0]
        self.assertEqual(task.params["duration"], "45")
        self.assertIsNone(task.params["size"])
        self.window._vid_audio_ref_url_list = ["https://example.com/ref.mp3"]
        self.window.on_generate_video()
        self.window.scheduler.enqueue.assert_called_once()
        self.assertIn("50", self.warning.call_args.args[-1])

    def test_keyframe_submission_requires_a_first_frame_and_excludes_references(self):
        self.select_video("happywan-720-fixed-nv")
        self.window.video_prompt_input.setPlainText("test")
        self.window._vid_end_frame["url"] = "https://example.com/end.png"
        self.window.on_generate_video()
        self.assertIn("首帧", self.warning.call_args.args[-1])
        self.window._vid_start_frame["url"] = "https://example.com/start.png"
        self.window._vid_img_ref_data_list = [{"url": "https://example.com/ref.png"}]
        self.window.on_generate_video()
        self.assertIn("任选一种", self.warning.call_args.args[-1])
        self.window.scheduler.enqueue.assert_not_called()
        self.window._vid_img_ref_data_list.clear()
        self.window.on_generate_video()
        task = self.window.scheduler.enqueue.call_args.args[0]
        self.assertEqual(task.params["start_image_url"], "https://example.com/start.png")
        self.assertEqual(task.params["end_image_url"], "https://example.com/end.png")
        self.assertEqual(task.params["orientation_label"], "首帧比例")

    def test_seedance_audio_only_depends_on_model(self):
        self.select_video("Doubao-Seedance-2.0-mini")
        self.window.video_prompt_input.setPlainText("@音频1")
        self.window._vid_audio_ref_url_list = ["https://example.com/music.mp3"]
        self.window.on_generate_video()
        self.window.scheduler.enqueue.assert_not_called()
        self.select_video("Doubao-Seedance-2.5")
        self.window.video_prompt_input.setPlainText("@audio1")
        self.window.on_generate_video()
        self.window.scheduler.enqueue.assert_called_once()
        self.window._vid_audio_ref_url_list = ["data:audio/mp3;base64,dGVzdA=="]
        self.window.on_generate_video()
        self.window.scheduler.enqueue.assert_called_once()
        self.assertIn("Base64", self.warning.call_args.args[-1])

    def test_total_reference_count_blocks_generation(self):
        self.select_video("sd-2-fast-480")
        self.window.video_prompt_input.setPlainText("test")
        self.window._vid_img_ref_data_list = [{"url": "https://example.com/image.png"}] * 9
        self.window._vid_video_ref_url_list = ["https://example.com/video.mp4"] * 3
        self.window._vid_audio_ref_url_list = ["https://example.com/audio.mp3"]
        self.assertEqual(self.window._remaining_video_ref_slots(), 0)
        self.window.on_generate_video()
        self.warning.assert_called_once()
        self.assertIn("12", self.warning.call_args.args[-1])
        self.window.scheduler.enqueue.assert_not_called()

    def test_seedance_task_has_ratio_resolution_and_audio_choice(self):
        self.select_video("Doubao-Seedance-2.5")
        self.window.video_prompt_input.setPlainText("test")
        self.window.vid_ratio_combo.setCurrentText("16:9")
        self.window.vid_size_combo.setCurrentText("1080p")
        self.window.video_duration_combo.setCurrentText("自动")
        self.window.video_generate_audio_checkbox.setChecked(False)
        self.window.on_generate_video()
        task = self.window.scheduler.enqueue.call_args.args[0]
        self.assertIsNone(task.params["size"])
        self.assertEqual(task.params["sd_ratio"], "16:9")
        self.assertEqual(task.params["orientation_label"], "16:9")
        self.assertEqual(task.params["video_resolution"], "1080p")
        self.assertEqual(task.params["duration"], "-1")
        self.assertTrue(task.summary["label"].endswith("自动"))
        self.assertIs(task.params["generate_audio"], False)
        self.warning.assert_not_called()

    def test_video_task_card_shows_download_progress(self):
        task = app.Task("video", {}, {"label": "minimax-h3", "count": 1})
        task.status = "running"
        card = app.TaskCard(task, self.window)
        self.window.scheduler.all_tasks[task.id] = task
        self.window._task_cards[task.id] = card

        self.window._on_task_progress(task.id, "第1个视频: 正在下载...")

        self.assertEqual(card.status_lbl.text(), "下载中")

    def test_sd_video_reference_requires_an_image(self):
        self.select_video("sd-2-vip-480")
        self.window.video_prompt_input.setPlainText("test")
        self.window._vid_video_ref_url_list = ["https://example.com/video.mp4"]
        self.window.on_generate_video()
        self.warning.assert_called_once()
        self.window.scheduler.enqueue.assert_not_called()


if __name__ == "__main__":
    unittest.main()
