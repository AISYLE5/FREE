# FREE

通过 MuMu Player 12 的 ADB 控制已登录的 Android App，执行自定义的任务。

可在「任务管理」中自定义任务流程。支持 OCR 和 UI hierarchy 识别。

## 使用前准备

- Windows
- Python 3.11 或更高版本
- MuMu Player 12

模拟器参数 `1080x1920`、`480 dpi`。

## 源码运行

```powershell
git clone https://github.com/AISYLE5/FREE

cd FREE

python -m pip install -e .

python main.py
```

## 项目结构

```text
FREE/
├─ free_app/                        # 核心 Python 包（按层分包）
│  ├─ app.py                        # GUI 入口：main / create_window / 默认基准目录
│  ├─ core/                         # 领域层：常量、模型、动作规格、日志与通用工具（不含 Qt）
│  ├─ config/                       # 配置层：设置清洗、读写与任务/动作库加载
│  │  ├─ settings_schema.py         #   默认值、白名单与清洗
│  │  ├─ settings_io.py             #   设置文件加载/保存/单点读-改-写
│  │  └─ loader.py                  #   任务目录、动作库与 ${var} 变量替换
│  ├─ device/                       # 设备接入层：ADB、MuMu 控制、设备侧 UI 树
│  │  └─ ocr/                       #   本地 OCR 引擎封装与模型下载管理
│  ├─ engine/                       # 动作引擎：AutomationEngine 与动作处理器注册表
│  ├─ runtime/                      # 执行层：工作线程、任务重试、实例锁、App 清理
│  ├─ services/                     # 支撑服务：邮件通知、今日完成记录、回收站治理
│  └─ ui/                           # 表现层
│     ├─ main_window.py             #   窗口容器：页面切换、运行编排、日志落盘
│     ├─ main_page.py               #   主页：任务列表、页头、设备状态、运行日志
│     ├─ settings.py                #   设置页与设置对话框
│     ├─ task_manager.py            #   任务管理页（页面/编辑器/查看器）
│     ├─ theme.py / theme_qss.py    #   设计令牌与全部 QSS（样式唯一来源）
│     ├─ layout.py / widgets.py     #   布局骨架、按钮工厂与共享控件
│     └─ message_box.py 等          #   中文消息框、后台任务等基础设施
├─ tests/                           # 自动化测试（与 free_app 对应）
├─ config/                          # 用户配置（settings.json 与 task_completions.json 运行时生成）
├─ logs/ screenshots/ models/       # 运行产物：日志、截图、OCR 模型
├─ main.py                          # 根目录启动入口
├─ pyproject.toml                   # 依赖、打包与 ruff/mypy/coverage 配置
├─ ARCHITECTURE.md                  # 架构与模块说明
├─ LICENSE                          # MIT 许可证
└─ README.md                        # 本说明
```
