"""打包 FREE 为 Windows 单目录应用。

产物直接落在 dist/ 根目录（exe 与 _internal/ 同级，不再套一层 FREE/）：
    dist/FREE.exe
    dist/_internal/...
中间文件在 cache/pyinstaller/（已忽略，可随时删）。

用法：
    python package.py            # 单目录（推荐，启动快）
    python package.py --onefile  # 单文件 exe（启动稍慢）

dist/ 是纯构建产物目录：每次打包都会先整个删除再写入，不留旧产物。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
WORK = ROOT / "cache" / "pyinstaller"
# PyInstaller 的 --distpath：先打包到这里，再铺到 dist/ 根目录。
STAGE = WORK / "stage"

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
EXCLUDES = [
    "tkinter",
    "matplotlib",
    "pandas",
    "scipy",
    "IPython",
    "pytest",
    "mypy",
    "ruff",
]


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
    for module in EXCLUDES:
        command += ["--exclude-module", module]
    command.append(str(ROOT / "main.py"))

    print("开始打包...")
    result = subprocess.run(command, cwd=ROOT, check=False)
    if result.returncode != 0:
        print("打包失败")
        return result.returncode

    executable = _publish()
    shutil.rmtree(STAGE, ignore_errors=True)
    print("打包完成:", executable)
    return 0


def main(argv: list[str]) -> int:
    return build(onefile="--onefile" in argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
