from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from free_app.core.helpers import OcrBox
from free_app.device.ocr.models import OcrError, model_root


class OcrInitializationError(OcrError):
    """模型或运行环境无法初始化，重新截屏无法恢复。"""


def _create_session_without_cache(model_path: str | Path, options: Any) -> Any:
    """沿用 onnxocr 的线程设置，只在内存中优化模型。"""

    import onnxruntime

    options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL
    return onnxruntime.InferenceSession(
        str(model_path), sess_options=options, providers=["CPUExecutionProvider"]
    )


class OnnxOcrClient:
    """基于 onnxocr ONNX 流水线的本地 PP-OCRv5/v6 OCR。

    从本地模型目录加载设置中选择的 ``det``/``rec`` 模型，并暴露与
    自动化引擎相同的 ``recognize(image_bytes) -> list[str]`` 接口。
    """

    def __init__(
        self,
        models_directory: Path,
        det_model: str,
        rec_model: str,
        use_angle_cls: bool = False,
    ):
        self.models_directory = Path(models_directory)
        self.det_model = det_model
        self.rec_model = rec_model
        self.use_angle_cls = use_angle_cls
        self._engine: Any = None

    def models_ready(self) -> bool:
        det = self.models_directory / self.det_model
        rec = self.models_directory / self.rec_model
        return (
            (det / "inference.onnx").is_file()
            and (rec / "inference.onnx").is_file()
            and (rec / "dict.txt").is_file()
        )

    def _ensure_engine(self) -> Any:
        if self._engine is not None:
            return self._engine
        if not self.models_ready():
            raise OcrInitializationError(
                f"OCR 模型未就绪: {self.det_model} / {self.rec_model}，请在设置中下载"
            )
        try:
            from onnxocr.onnx_paddleocr import ONNXPaddleOcr

            det = self.models_directory / self.det_model
            rec = self.models_directory / self.rec_model
            self._engine = ONNXPaddleOcr(
                det_model_dir=str(det / "inference.onnx"),
                rec_model_dir=str(rec / "inference.onnx"),
                rec_char_dict_path=str(rec / "dict.txt"),
                cls_model_dir="",
                use_angle_cls=self.use_angle_cls,
                use_openvino=False,
                onnx_session_factory=_create_session_without_cache,
            )
        except ImportError as exc:
            raise OcrInitializationError(f"OCR 依赖加载失败: {exc}") from exc
        except Exception as exc:
            raise OcrInitializationError(
                f"OCR 初始化失败: {self.det_model} / {self.rec_model}: {exc}"
            ) from exc
        return self._engine

    def recognize(self, image: bytes) -> list[str]:
        return [text for text, _points in self.recognize_with_boxes(image)]

    def recognize_with_boxes(self, image: bytes) -> list[OcrBox]:
        """识别文本，并返回每条文本及其检测四边形框。

        每个四边形框是截图坐标系下四个 ``(x, y)`` 角点组成的列表，
        调用方因此可以点击文本的实际位置，而不必依赖固定坐标。
        """
        import cv2
        import numpy as np

        array = cv2.imdecode(np.frombuffer(image, dtype=np.uint8), cv2.IMREAD_COLOR)
        if array is None:
            raise OcrError("OCR 截图解码失败")
        result = self._ensure_engine().ocr(array)
        if not result:
            return []
        boxes: list[OcrBox] = []
        for item in result[0]:
            try:
                text = str(item[1][0])
                quad = item[0]
            except (TypeError, IndexError, ValueError):
                continue
            text = text.strip()
            points: list[tuple[int, int]] = []
            if isinstance(quad, (list, tuple)):
                for point in quad:
                    try:
                        points.append(
                            (
                                round(float(point[0])),
                                round(float(point[1])),
                            )
                        )
                    except (TypeError, ValueError, IndexError):
                        continue
            if text and len(points) >= 3:
                boxes.append((text, points))
        return boxes

    def __call__(self, image: bytes) -> list[str]:
        return self.recognize(image)


def build_ocr_client(
    settings: dict[str, Any],
    base_directory: Path,
    log_callback: Callable[[str], None] | None = None,
) -> OnnxOcrClient:
    """构建本地 onnxocr 客户端；模型缺失要等到识别阶段才报错。"""

    client = OnnxOcrClient(
        model_root(settings, base_directory),
        det_model=str(settings.get("ocr_det_model", "PP-OCRv6_small_det")),
        rec_model=str(settings.get("ocr_rec_model", "PP-OCRv6_small_rec")),
    )
    if not client.models_ready() and log_callback:
        log_callback(
            f"OCR 模型未就绪: {client.det_model} / {client.rec_model}，请在设置页下载"
        )
    return client


def ocr_models_ready(settings: dict[str, Any], base_directory: Path) -> bool:
    """当前设置选中的 OCR 模型是否已下载就绪。

    供运行前的提示使用：任务用到 OCR 而模型没下载时，先告诉用户，
    而不是让任务跑到那一步才失败。
    """

    client = build_ocr_client(settings, base_directory)
    return client.models_ready()
