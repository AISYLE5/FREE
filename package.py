r"""打包 FREE 为 Windows 单目录应用。

产物直接落在 dist/ 根目录（exe 与 _internal/ 同级，不再套一层 FREE/）：
    dist/FREE.exe
    dist/_internal/...
中间文件在 cache/pyinstaller/（已忽略，可随时删）。

用法：
    python package.py            # 单目录（推荐，启动快）
    python package.py --onefile  # 单文件 exe（启动稍慢）

dist/ 是纯构建产物目录：每次打包都会先整个删除再写入，不留旧产物。

体积裁剪分两层：
    1. MODULE_EXCLUDES —— 整模块不要（如 openvino 只在用不到的分支里导入）。
    2. EXCLUDED_PATTERNS —— 运行时不依赖、但会被依赖包或 PyInstaller 钩子
       顺带收进产物的文件（如 OpenCV 的视频解码后端、Qt 的多余插件）。
命中第 2 层的文件在发布前从暂存目录移出，放到 D:\DELETE\FREE-build-excluded\
下（移动而非删除），产物里就不再有它们。
"""

from __future__ import annotations

import fnmatch
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
WORK = ROOT / "cache" / "pyinstaller"
# PyInstaller 的 --distpath：先打包到这里，再铺到 dist/ 根目录。
STAGE = WORK / "stage"
# 裁下来的文件放这里（移动，不删除）。
EXCLUDED_DIR = Path(r"D:\DELETE\FREE-build-excluded")

# 随应用分发、但用户可编辑的资源：config 模板与内置任务/动作库。
# settings.json 与 task_completions.json 是运行时生成的用户数据，不打包。
DATA_FILES = [
    ("config/settings.example.json", "config"),
    ("config/tasks", "config/tasks"),
    ("config/actions", "config/actions"),
]

# PyInstaller 静态分析看不到的运行时导入（函数内延迟导入 + OCR 可选依赖）。
HIDDEN_IMPORTS = [
    "onnxocr",
    "onnxocr.predict_base",
    "onnxocr.onnx_paddleocr",
    "onnxruntime",
    "cv2",
    "numpy",
]

# 确认用不到、打进来只会增大体积的模块。
# openvino / pythonnet 只在 onnxocr 的 use_openvino 分支里才会被 import，
# 本程序固定走 onnxruntime 的 CPU provider，那条分支不会执行。
MODULE_EXCLUDES = [
    "tkinter",
    "matplotlib",
    "pandas",
    "scipy",
    "IPython",
    "pytest",
    "mypy",
    "ruff",
    "openvino",
    "pythonnet",
    "clr_loader",
]

# 产物里不要的文件：模式相对 _internal/，用 fnmatch 匹配（* 可跨目录）。
EXCLUDED_PATTERNS = [
    # openvino 及其附属包（MODULE_EXCLUDES 之外的兜底）。
    "openvino/*",
    "openvino-*",
    "pythonnet/*",
    "clr_loader/*",
    # OpenCV 的视频解码后端：只用 cv2 解码截图，从不打开视频文件。
    "cv2/opencv_videoio_ffmpeg*.dll",
    # onnxruntime-directml 的 DirectML 运行时：推理只用 CPUExecutionProvider。
    "onnxruntime/capi/DirectML.dll",
    # 从 MySQL 安装目录串进来的 OpenSSL 副本：Python 自带的那份（libcrypto-3.dll、
    # libssl-3.dll）才是 _ssl/_hashlib 要用的，这两份只有彼此互引。
    "libcrypto-3-x64.dll",
    "libssl-3-x64.dll",
    # Qt 用不到的部分：QML/Quick、PDF、SVG、Network、OpenGL 扩展、虚拟键盘。
    "PySide6/Qt6Quick.dll",
    "PySide6/Qt6Qml.dll",
    "PySide6/Qt6QmlMeta.dll",
    "PySide6/Qt6QmlModels.dll",
    "PySide6/Qt6QmlWorkerScript.dll",
    "PySide6/Qt6VirtualKeyboard.dll",
    "PySide6/Qt6OpenGL.dll",
    "PySide6/Qt6Network.dll",
    "PySide6/Qt6Pdf.dll",
    "PySide6/Qt6Svg.dll",
    "PySide6/QtNetwork.pyd",
    # Mesa 软件 OpenGL：界面走 raster 引擎，从不建 OpenGL 上下文。
    "PySide6/opengl32sw.dll",
    # 翻译文件：界面文案是程序内写死的中文，没有装任何 QTranslator。
    "PySide6/translations/*",
    # 上述 Qt 组件对应的插件（TLS、虚拟键盘、SVG/PDF 图标等）。
    "PySide6/plugins/tls/*",
    "PySide6/plugins/networkinformation/*",
    "PySide6/plugins/platforminputcontexts/*",
    "PySide6/plugins/iconengines/*",
    "PySide6/plugins/generic/qtuiotouchplugin.dll",
    "PySide6/plugins/imageformats/qpdf.dll",
    "PySide6/plugins/imageformats/qsvg.dll",
    "PySide6/plugins/imageformats/qgif.dll",
    "PySide6/plugins/imageformats/qicns.dll",
    "PySide6/plugins/imageformats/qwbmp.dll",
    "PySide6/plugins/imageformats/qtga.dll",
    "PySide6/plugins/imageformats/qtiff.dll",
    "PySide6/plugins/imageformats/qwebp.dll",
    "PySide6/plugins/platforms/qdirect2d.dll",
    # Pillow 的 AVIF/WebP 编解码：界面与 OCR 只处理 PNG/JPEG。
    "PIL/_avif*.pyd",
    "PIL/_webp*.pyd",
]


def _excluded(relative: str) -> bool:
    """判断 _internal 下的相对路径是否属于要裁掉的产物。"""

    return any(fnmatch.fnmatch(relative, pattern) for pattern in EXCLUDED_PATTERNS)


def _prune(internal: Path) -> tuple[int, int]:
    r"""把产物里用不到的文件移出暂存目录。

    移到 D:\DELETE\FREE-build-excluded\ 下保留（不删除），返回
    ``(文件数, 字节数)``。
    """

    if not internal.is_dir():
        return 0, 0

    moved = 0
    total = 0
    files = sorted(internal.rglob("*"), key=lambda item: len(item.parts), reverse=True)
    for path in files:
        if path.is_dir():
            continue
        relative = path.relative_to(internal).as_posix()
        if not _excluded(relative):
            continue
        destination = EXCLUDED_DIR / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        size = path.stat().st_size
        shutil.move(str(path), str(destination))
        moved += 1
        total += size

    # 清掉因此变空的目录，产物结构保持干净。
    for path in sorted(internal.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()

    return moved, total


def _publish() -> Path:
    """把暂存目录里的产物铺到 dist/ 根目录，返回主产物路径。

    单目录模式暂存的是 ``stage/FREE/``，其内容（``FREE.exe`` 与
    ``_internal/``）直接搬到 ``dist/`` 下，去掉中间那一层；单文件模式
    暂存的 ``stage/FREE.exe`` 同样搬到 ``dist/``。
    """

    if not STAGE.is_dir():
        raise FileNotFoundError(f"找不到打包暂存目录: {STAGE}")
    entries = list(STAGE.iterdir())
    if len(entries) != 1:
        raise RuntimeError(f"暂存目录内容异常: {[path.name for path in entries]}")
    payload = entries[0]

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True, exist_ok=True)

    if payload.is_dir():
        for item in payload.iterdir():
            shutil.move(str(item), str(DIST / item.name))
        return DIST / "FREE.exe"
    shutil.move(str(payload), str(DIST / payload.name))
    return DIST / payload.name


def build(onefile: bool = False) -> int:
    """调用 PyInstaller 生成 dist/FREE.exe（单目录时另有 dist/_internal/）。"""

    WORK.mkdir(parents=True, exist_ok=True)

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "FREE",
        "--distpath",
        str(STAGE),
        "--workpath",
        str(WORK),
        "--specpath",
        str(WORK),
        "--onefile" if onefile else "--onedir",
    ]
    separator = ";" if sys.platform == "win32" else ":"
    for source, target in DATA_FILES:
        command += ["--add-data", f"{ROOT / source}{separator}{target}"]
    for module in HIDDEN_IMPORTS:
        command += ["--hidden-import", module]
    for module in MODULE_EXCLUDES:
        command += ["--exclude-module", module]
    command.append(str(ROOT / "main.py"))

    print("开始打包...")
    result = subprocess.run(command, cwd=ROOT, check=False)
    if result.returncode != 0:
        print("打包失败")
        return result.returncode

    if not onefile:
        moved, total = _prune(STAGE / "FREE" / "_internal")
        print(f"已裁掉 {moved} 个无用文件，共 {total / 1048576:.1f} MB")
    else:
        print("单文件模式：文件级裁剪不适用（全部内容已压进 exe）")

    executable = _publish()
    shutil.rmtree(STAGE, ignore_errors=True)
    print("打包完成:", executable)
    return 0


def main(argv: list[str]) -> int:
    return build(onefile="--onefile" in argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
