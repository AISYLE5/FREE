r"""打包 FREE 为 Windows 单目录应用。

产物直接落在 dist/ 根目录（exe 与 _internal/ 同级，不再套一层 FREE/）：
    dist/FREE.exe
    dist/_internal/...
中间文件在 cache/pyinstaller/（已忽略，可随时删）。

用法：
    python package.py            # 单目录（推荐，启动快）
    python package.py --onefile  # 单文件 exe（启动稍慢）

发布前校验新产物，并将旧 dist/ 连同其中的用户数据一起归档。

体积裁剪分两层：
    1. MODULE_EXCLUDES —— 整模块不要（如 openvino 只在用不到的分支里导入）。
    2. EXCLUDED_PATTERNS —— 运行时不依赖、但会被依赖包或 PyInstaller 钩子
       顺带收进产物的文件（如 OpenCV 的视频解码后端、Qt 的多余插件）。
每次打包使用独立的归档目录，保留旧产物和裁剪出的文件。
"""

from __future__ import annotations

import fnmatch
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "pyproject.toml"
DIST = ROOT / "dist"
WORK = ROOT / "cache" / "pyinstaller"
# PyInstaller 的 --distpath：先打包到这里，再铺到 dist/ 根目录。
STAGE = WORK / "stage"


def _new_archive() -> Path:
    """本机可通过 config/build.local.toml 指定归档根目录。"""

    config = ROOT / "config" / "build.local.toml"
    base = ROOT / "cache" / "build-archive"
    if config.is_file():
        settings = tomllib.loads(config.read_text(encoding="utf-8"))
        base = ROOT / settings["archive_directory"]
    base = base.resolve()
    if base.drive.casefold() != ROOT.drive.casefold():
        raise ValueError("归档目录和项目需要位于同一磁盘分区")
    if any(base.is_relative_to(path.resolve()) for path in (DIST, WORK)):
        raise ValueError("归档目录不能位于发布目录或打包工作目录内")
    archive = base / f"FREE-build-{datetime.now():%Y%m%d_%H%M%S_%f}"
    archive.mkdir(parents=True)
    return archive


def _project_version() -> str:
    """读取 pyproject.toml 的 version，作为版本号的唯一来源。"""

    data = tomllib.loads(PROJECT.read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def _version_tuple(version: str) -> tuple[int, int, int, int]:
    """把 0.1.0 这样的版本号补成 VSVersionInfo 需要的四段元组。"""

    parts: list[int] = []
    for chunk in version.split(".")[:4]:
        digits = "".join(char for char in chunk if char.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts[:4])  # type: ignore[return-value]


def _write_version_file() -> Path:
    """生成 PyInstaller 的 --version-file，让 exe 属性页带版本与产品名。"""

    version = _project_version()
    numbers = _version_tuple(version)
    target = WORK / "version_info.txt"
    target.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={numbers},
    prodvers={numbers},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0),
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404b0',
        [
          StringStruct('CompanyName', 'AISYLE5'),
          StringStruct('FileDescription', 'FREE - MuMu 自动化控制台'),
          StringStruct('FileVersion', '{version}'),
          StringStruct('InternalName', 'FREE'),
          StringStruct('LegalCopyright', 'Copyright (c) 2026 AISYLE5 - MIT License'),
          StringStruct('OriginalFilename', 'FREE.exe'),
          StringStruct('ProductName', 'FREE'),
          StringStruct('ProductVersion', '{version}'),
        ],
      )
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])]),
  ],
)
""",
        encoding="utf-8",
    )
    return target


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


def _prune(internal: Path, excluded: Path) -> tuple[int, int]:
    """将裁剪出的文件移至本次归档，返回文件数和字节数。"""

    if not internal.is_dir():
        return 0, 0

    moved = 0
    total = 0
    for path in internal.rglob("*"):
        if path.is_dir():
            continue
        relative = path.relative_to(internal).as_posix()
        if not _excluded(relative):
            continue
        destination = excluded / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        size = path.stat().st_size
        path.rename(destination)
        moved += 1
        total += size

    return moved, total


def _publish(archive: Path) -> Path:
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
    release = payload if payload.is_dir() else STAGE
    if not (release / "FREE.exe").is_file():
        raise FileNotFoundError(f"暂存目录缺少 FREE.exe: {release}")
    if payload.is_dir() and not (release / "_internal").is_dir():
        raise FileNotFoundError(f"暂存目录缺少 _internal: {release}")

    previous = archive / "dist"
    if DIST.exists():
        DIST.rename(previous)
    try:
        release.rename(DIST)
    except OSError:
        if previous.exists() and not DIST.exists():
            previous.rename(DIST)
        raise
    return DIST / "FREE.exe"


def build(onefile: bool = False) -> int:
    """调用 PyInstaller 生成 dist/FREE.exe（单目录时另有 dist/_internal/）。"""

    archive = _new_archive()
    print(f"本次打包归档目录: {archive}")
    if WORK.exists():
        WORK.rename(archive / "work")
    WORK.mkdir(parents=True)

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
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
    command += ["--version-file", str(_write_version_file())]
    command.append(str(ROOT / "main.py"))

    print(f"开始打包 FREE {_project_version()}...")
    result = subprocess.run(command, cwd=ROOT, check=False)
    if result.returncode != 0:
        print("打包失败")
        return result.returncode

    if not onefile:
        moved, total = _prune(STAGE / "FREE" / "_internal", archive / "excluded")
        print(f"已裁掉 {moved} 个无用文件，共 {total / 1048576:.1f} MB")
    else:
        print("单文件模式：文件级裁剪不适用（全部内容已压进 exe）")

    executable = _publish(archive)
    print("打包完成:", executable)
    return 0


def main(argv: list[str]) -> int:
    return build(onefile="--onefile" in argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
