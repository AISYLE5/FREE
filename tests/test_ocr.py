from __future__ import annotations

import tarfile
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from free_app.device.ocr import models as ocr_models
from free_app.device.ocr.engine import OcrInitializationError, OnnxOcrClient, build_ocr_client
from free_app.device.ocr.models import (
    DET_MODELS,
    PP_OCR_MODELS,
    REC_MODELS,
    DownloadCancelled,
    OcrError,
    delete_model,
    download_model,
    installed_models,
    model_root,
    resolve_download_sources,
)
from free_app.services.trash import TrashError

from tests.helpers import sanitized_settings


def make_model_directory(root: Path, name: str, *, with_dict: bool = False) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "inference.onnx").write_bytes(b"onnx")
    if with_dict:
        (directory / "dict.txt").write_text("a\n", encoding="utf-8")
    return directory


class CatalogTests(unittest.TestCase):
    def test_catalog_splits_detectors_and_recognizers(self) -> None:
        self.assertTrue(DET_MODELS)
        self.assertTrue(REC_MODELS)
        self.assertFalse(set(DET_MODELS) & set(REC_MODELS))
        for name in DET_MODELS + REC_MODELS:
            with self.subTest(name=name):
                info = PP_OCR_MODELS[name]
                self.assertGreater(info.size_mb, 0)
                self.assertTrue(info.url.endswith(".tar"))

    def test_recognizers_declare_their_dictionary(self) -> None:
        for name in REC_MODELS:
            with self.subTest(name=name):
                expected = "ppocrv6_dict.txt" if "v6" in name else "ppocrv5_dict.txt"
                self.assertEqual(PP_OCR_MODELS[name].dict_file, expected)
        for name in DET_MODELS:
            with self.subTest(name=name):
                self.assertIsNone(PP_OCR_MODELS[name].dict_file)

    def test_model_root_resolves_relative_and_absolute_paths(self) -> None:
        base = Path("base")
        self.assertEqual(model_root(sanitized_settings(), base), base / "models")
        self.assertEqual(
            model_root(sanitized_settings({"ocr_model_directory": "custom"}), base),
            base / "custom",
        )
        self.assertEqual(
            model_root(sanitized_settings({"ocr_model_directory": str(Path("D:/abs"))}), base),
            Path("D:/abs"),
        )

    def test_download_sources_expand_auto_into_every_mirror(self) -> None:
        self.assertEqual(resolve_download_sources("auto"), ("baidu", "modelscope", "huggingface"))
        self.assertEqual(resolve_download_sources("modelscope"), ("modelscope",))
        with self.assertRaisesRegex(OcrError, "未知 OCR 下载源"):
            resolve_download_sources("bogus")


class InstalledModelTests(unittest.TestCase):
    def test_detection_requires_the_expected_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_model_directory(root, "PP-OCRv6_small_det")
            make_model_directory(root, "PP-OCRv6_small_rec")
            installed = installed_models(root)
            self.assertTrue(installed["PP-OCRv6_small_det"])
            self.assertFalse(installed["PP-OCRv6_small_rec"])
            (root / "PP-OCRv6_small_rec" / "dict.txt").write_text("a\n", encoding="utf-8")
            self.assertTrue(installed_models(root)["PP-OCRv6_small_rec"])


class DownloadTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_installed_models_are_not_downloaded_again(self) -> None:
        make_model_directory(self.root, "PP-OCRv6_small_det")
        with patch.object(ocr_models, "_download_file") as download:
            target = download_model("PP-OCRv6_small_det", self.root)
        self.assertEqual(target, self.root / "PP-OCRv6_small_det")
        download.assert_not_called()

    def test_unknown_names_are_rejected(self) -> None:
        with self.assertRaisesRegex(OcrError, "未知 OCR 模型"):
            download_model("nope", self.root)

    def test_tar_archives_are_extracted_and_validated(self) -> None:
        archive = self.root / "model.tar"
        payload = self.root / "payload"
        payload.mkdir()
        (payload / "inference.onnx").write_bytes(b"onnx")
        with tarfile.open(archive, "w") as tar:
            tar.add(payload / "inference.onnx", arcname="model/inference.onnx")
        target = self.root / "target"
        ocr_models._extract_tar(archive, target)
        self.assertTrue((target / "inference.onnx").is_file())
        self.assertFalse(archive.exists())

    def test_tar_without_the_model_is_rejected(self) -> None:
        archive = self.root / "empty.tar"
        with tarfile.open(archive, "w") as tar:
            tar.add(__file__, arcname="other.txt")
        with self.assertRaisesRegex(OcrError, "缺少 inference.onnx"):
            ocr_models._extract_tar(archive, self.root / "target")

    def test_downloads_retry_once_then_fail(self) -> None:
        with patch.object(ocr_models.urllib.request, "urlopen", side_effect=OSError("down")) as open_url:
            with self.assertRaisesRegex(OcrError, "OCR 模型下载失败"):
                ocr_models._download_file("http://x", self.root / "f.bin", None)
        self.assertEqual(open_url.call_count, ocr_models.DOWNLOAD_ATTEMPTS)

    def test_cancellation_propagates_immediately(self) -> None:
        class Cancelled:
            def is_set(self) -> bool:
                return True

        with patch.object(ocr_models.urllib.request, "urlopen") as open_url:
            response = open_url.return_value.__enter__.return_value
            response.headers = {}
            response.read.return_value = b"chunk"
            with self.assertRaises(DownloadCancelled):
                ocr_models._download_file("http://x", self.root / "f.bin", None, Cancelled())

    def test_empty_downloads_are_rejected(self) -> None:
        class Response:
            def __init__(self) -> None:
                self.headers: dict = {}

            def read(self, _size: int) -> bytes:
                return b""

            def __enter__(self):
                return self

            def __exit__(self, *_exc) -> None:
                return None

        with patch.object(ocr_models.urllib.request, "urlopen", return_value=Response()):
            with self.assertRaisesRegex(OcrError, "下载结果为空"):
                ocr_models._download_file("http://x", self.root / "f.bin", None)

    def test_dictionary_falls_back_to_the_second_source(self) -> None:
        attempts: list[str] = []

        def fake_download(url: str, target: Path, *_args) -> None:
            attempts.append(url)
            if "raw.githubusercontent" in url:
                raise OSError("blocked")
            target.write_text("a\n", encoding="utf-8")

        with patch.object(ocr_models, "_download_file", side_effect=fake_download):
            ocr_models._download_dict("ppocrv6_dict.txt", self.root / "dict.txt")
        self.assertEqual(len(attempts), 2)

    def test_mirror_layout_writes_files_and_dictionary(self) -> None:
        written: list[Path] = []

        def fake_download(url: str, target: Path, *_args) -> None:
            written.append(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"data")

        with patch.object(ocr_models, "_download_file", side_effect=fake_download):
            target = download_model("PP-OCRv6_small_rec", self.root, source="modelscope")
        self.assertTrue((target / "inference.onnx").is_file())
        self.assertTrue((target / "dict.txt").is_file())
        self.assertTrue(any("inference.onnx" in path.name for path in written))

    def test_all_mirrors_failing_reports_the_model_name(self) -> None:
        with patch.object(ocr_models, "_download_file", side_effect=OSError("down")):
            with self.assertRaisesRegex(OcrError, "PP-OCRv6_small_det"):
                download_model("PP-OCRv6_small_det", self.root)
        self.assertFalse((self.root / "PP-OCRv6_small_det").exists())

    def test_unknown_source_is_rejected(self) -> None:
        with self.assertRaisesRegex(OcrError, "未知 OCR 下载源"):
            download_model("PP-OCRv6_small_det", self.root, source="bogus")


class DeleteModelTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_permanent_deletion_removes_the_directory(self) -> None:
        make_model_directory(self.root, "PP-OCRv6_small_det")
        delete_model("PP-OCRv6_small_det", self.root, "permanent")
        self.assertFalse((self.root / "PP-OCRv6_small_det").exists())

    def test_recycle_bin_is_the_default(self) -> None:
        make_model_directory(self.root, "PP-OCRv6_small_det")
        target = self.root / "PP-OCRv6_small_det"
        with patch(
            "free_app.device.ocr.models.send_to_recycle_bin",
            side_effect=lambda path: __import__("shutil").rmtree(path),
        ) as send:
            delete_model("PP-OCRv6_small_det", self.root)
        send.assert_called_once()
        self.assertFalse(target.exists())

    def test_recycle_failures_are_reported(self) -> None:
        make_model_directory(self.root, "PP-OCRv6_small_det")
        with patch(
            "free_app.device.ocr.models.send_to_recycle_bin",
            side_effect=TrashError("denied"),
        ), self.assertRaisesRegex(OcrError, "denied"):
            delete_model("PP-OCRv6_small_det", self.root)

    def test_unknown_or_missing_models_are_rejected(self) -> None:
        with self.assertRaisesRegex(OcrError, "未知 OCR 模型"):
            delete_model("nope", self.root)
        with self.assertRaisesRegex(OcrError, "未下载"):
            delete_model("PP-OCRv6_small_det", self.root)


class OcrClientTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def make_client(self, *, ready: bool = True) -> OnnxOcrClient:
        if ready:
            make_model_directory(self.root, "det")
            make_model_directory(self.root, "rec", with_dict=True)
        return OnnxOcrClient(self.root, "det", "rec")

    def test_models_ready_requires_onnx_and_dict(self) -> None:
        self.assertTrue(self.make_client().models_ready())
        empty = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, empty)
        self.assertFalse(OnnxOcrClient(empty, "det", "rec").models_ready())

    def test_missing_models_raise_before_loading_the_engine(self) -> None:
        with patch("cv2.imdecode", return_value="array"):
            with self.assertRaisesRegex(OcrError, "OCR 模型未就绪"):
                self.make_client(ready=False).recognize_with_boxes(b"bytes")

    def test_engine_is_created_once(self) -> None:
        client = self.make_client()
        fake_engine = type("Engine", (), {"ocr": lambda _self, _array: []})()
        with patch("onnxocr.onnx_paddleocr.ONNXPaddleOcr", return_value=fake_engine) as factory:
            with patch("cv2.imdecode", return_value="array"):
                client.recognize(b"one")
                client.recognize(b"two")
        factory.assert_called_once()

    def test_initialization_failure_preserves_the_model_error(self) -> None:
        client = self.make_client()
        with patch("onnxocr.onnx_paddleocr.ONNXPaddleOcr", side_effect=RuntimeError("bad model")):
            with self.assertRaisesRegex(OcrInitializationError, "det / rec: bad model"):
                client._ensure_engine()

    def test_boxes_are_normalized_from_the_engine_output(self) -> None:
        client = self.make_client()
        engine_result = [
            [
                ([[1.2, 2.6], [3, 4], [5, 6]], ("文本", 0.9)),
                ([[1, 2]], ("只有两个点", 0.9)),
                ("bad", ("无效", 0.1)),
            ]
        ]
        fake_engine = type("Engine", (), {"ocr": lambda _self, _array: engine_result})()
        with patch("onnxocr.onnx_paddleocr.ONNXPaddleOcr", return_value=fake_engine), patch(
            "cv2.imdecode", return_value="array"
        ):
            boxes = client.recognize_with_boxes(b"image")
        self.assertEqual(boxes, [("文本", [(1, 3), (3, 4), (5, 6)])])

    def test_undecodable_images_are_rejected(self) -> None:
        with patch("cv2.imdecode", return_value=None):
            with self.assertRaisesRegex(OcrError, "截图解码失败"):
                self.make_client().recognize_with_boxes(b"image")

    def test_build_client_uses_configured_models(self) -> None:
        settings = sanitized_settings(
            {"ocr_model_directory": str(self.root), "ocr_det_model": "det", "ocr_rec_model": "rec"}
        )
        make_model_directory(self.root, "det")
        make_model_directory(self.root, "rec", with_dict=True)
        client = build_ocr_client(settings, self.root)
        self.assertEqual((client.det_model, client.rec_model), ("det", "rec"))

    def test_build_client_logs_missing_models(self) -> None:
        settings = sanitized_settings({"ocr_model_directory": str(self.root)})
        logs: list[str] = []
        build_ocr_client(settings, self.root, logs.append)
        self.assertTrue(any("OCR 模型未就绪" in line for line in logs))

    def test_onnxocr_creates_both_sessions_without_disk_cache(self) -> None:
        # 让实际安装的 onnxocr 创建检测器和识别器，仅替换底层推理会话。
        client = self.make_client()
        with chdir(self.root), patch("onnxruntime.InferenceSession") as session:
            client._ensure_engine()

        self.assertEqual(session.call_count, 2)
        self.assertCountEqual(
            [Path(call.args[0]) for call in session.call_args_list],
            [self.root / name / "inference.onnx" for name in ("det", "rec")],
        )
        for call in session.call_args_list:
            self.assertEqual(call.kwargs["providers"], ["CPUExecutionProvider"])
            self.assertFalse(call.kwargs["sess_options"].optimized_model_filepath)
        self.assertFalse((self.root / "cache").exists())
