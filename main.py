"""根目录启动入口：只调用 :func:`free_app.app.main`。

真正的实现在 ``free_app/app.py``——入口不绑在界面层，
``python main.py`` 与控制台脚本 ``free`` 走同一条路径。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from free_app.app import main

if __name__ == "__main__":
    raise SystemExit(main())
