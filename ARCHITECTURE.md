# FREE 架构说明

FREE 是一个 **Windows 桌面端的安卓自动化工具**：通过 MuMu Player 12（`mumu-cli`）与 ADB
控制模拟器内已登录的 App，按用户在「任务管理」中自定义的流程执行签到、领奖、分享等操作。

本文描述项目当前的代码结构、数据流向与设计取舍。目录树见 [README](README.md)，模块实现见源码。

## 1. 分层结构

代码按依赖方向组织成七层：

```mermaid
flowchart TD
    UI["ui/（Qt Widgets）"] --> RUN["runtime/"]
    UI --> SVC["services/"]
    UI --> CFG["config/"]
    UI --> CORE["core/"]
    RUN --> ENG["engine/"]
    RUN --> DEV["device/"]
    RUN --> SVC
    RUN --> CFG
    RUN --> CORE
    SVC --> CFG
    SVC --> CORE
    ENG --> DEV
    ENG --> CORE
    DEV --> CORE
    CFG --> CORE
```

各层的定位：

| 层 | 内容 |
| --- | --- |
| `core` | 常量、数据模型、动作规格、日志格式、通用小工具。不含 Qt |
| `config` | 设置清洗、设置读写、任务与动作库加载 |
| `device` | ADB 封装、MuMu 控制、设备侧 UI 树解析、OCR |
| `engine` | `AutomationEngine`：把任务定义翻译成设备操作 |
| `runtime` | 工作线程、任务重试、实例锁、App 清理 |
| `services` | 邮件通知、今日完成记录、回收站 |
| `ui` | Qt 表现层：窗口、页面、控件、主题 |

## 2. 设计取舍

### 2.1 数据

设置只经 `load_settings()` 清洗，动作参数只经 `validate_action_params()` 校验，
完成记录只经 `sanitize_completions()` 清洗。下游拿到的是已解析的类型，不再各自做类型宽容。

`settings.json` / `tasks/*.json` 是用户配置，走「取消/保存」语义；
`task_completions.json` 是运行时状态，按格式校验、立即生效、可随时重建。两者不共用读写路径——
否则「重置完成时间」会被「取消保存」回滚（写入时机见第 4 节）。

### 2.2 样式

颜色、圆角、字号、字重、间距定义在 `ui/theme.py`，QSS 写在 `ui/theme_qss.py`，
页面模块只追加自己的例外规则。

按钮有五个语义角色：`primaryButton` / `secondaryButton` / `neutralButton` /
`dangerButton` / `stopButton`。差异只在配色，高度/圆角/内边距由样式表统一给出
（常高 `CONTROL_HEIGHT`，紧凑场景用 `CONTROL_HEIGHT_COMPACT`），所以成排按钮天然对齐，
执行状态切换只改文字不改几何、整排不跳动。

`settingsTaskList` 这个 objectName 被 5 个列表共用（任务列表、复合动作列表、动作列表、
内嵌步骤列表、动作编辑器里的步骤列表），分散在 `ui/task_manager.py` 的多个类里，
因此样式放在 `theme_qss.LIST_QSS`。写进任一页面模块，另一处就取不到。

### 2.3 模块组织

跨模块调用的可替换符号（`TaskWorker` / `QMessageBox` / `download_model` 这类）
走模块属性访问，而不是 `from ... import xxx`——后者在导入时把名字固定成快照，
替换实现不会生效。

一个类的方法写在同一个文件里。跨模块共用的样式、按钮工厂、消息框集中在
`ui/theme_qss.py` 与 `ui/layout.py`，其余按功能分文件。

不用 `sys.modules[__name__]` 造模块自别名，也不用 `__getattr__` 透传页面控件；
调用方直接访问 `window.main_page.task_list` 这样的页面对象。

### 2.4 表现层的模块划分

`ui/` 按职责分文件：

| 模块 | 职责 |
| --- | --- |
| `theme.py` / `theme_qss.py` | 设计令牌与全部 QSS |
| `layout.py` | 按钮工厂、页头、卡片与设置行骨架（`settings_page` / `option_card` / `settings_row`）、滚动页面 |
| `widgets.py` / `message_box.py` | 共享控件、中文消息框 |
| `common.py` | 上述基础设施的对外入口 |
| `background_task.py` / `run_log.py` | 后台任务派发、运行日志缓冲与落盘 |
| `main_page.py` / `settings.py` / `task_manager.py` | 三个页面（含各自的外壳与对话框） |
| `ocr_panel.py` / `completion_panel.py` | 设置页里两块独立分页：OCR 模型、任务执行（执行次数 + 今日完成） |
| `action_editor.py` / `viewers.py` | 任务管理页的动作编辑器与嵌入式查看器 |
| `main_window.py` | 窗口容器：页面切换、运行编排、退出收尾 |

### 2.5 设备

模拟器固定为 1080×1920 / 480dpi。引擎连接后会读一次设备规格，不一致时按任务失败处理
（`engine._log_screen_info()`）。这是「点击坐标直接落屏」的前提。

程序不猜 MuMu 装在哪里：`resolve_adb_path()` / `mumu_cli_path()` 只按「设置里的完整路径 →
设置的安装目录下常见布局」查找，都没有就抛 `MuMuError` 提示去设置里选目录。返回一个不存在的
默认路径会把真实原因（没配置）掩盖成「找不到 ADB: 某个用户从没填过的位置」。

## 3. 动作系统

**原子动作**由 `core/action_schema.ATOMIC_TYPES` 声明，`engine._ACTION_HANDLERS` 一一对应。
两者在模块加载时比对，对不上会直接抛 `RuntimeError`。参数的唯一来源是 `ParamSpec`，
本文不罗列。

**复合动作**在加载期展开（`config.loader._expand_action`），因此引擎只认识原子动作。
展开支持 `${var}` 占位符（含列表拼接与类型还原）、循环引用检测。

复合动作不接受 `retries`：它本身不执行，重试由内部每个步骤各自的「失败后重试(次)」
负责。早期版本在这里提供一个下放值，它在界面上不显示、语义又与步骤自己的值叠加，
容易两头都配却只生效一个，因此连同下放逻辑一起删除。

**上下文变量**：检测结果写入内部变量 `_branch_match` / `_swipe_until_match`
及其 `_found` / `_coord`（命中文本中心坐标）/ `_count`。这些名字只由引擎写、只由
引擎读，不出现在参数与配置里——用户接触到的只有 `branch` 的分支表与
`swipe_until` 的"滑到看见目标为止"。

**`branch` 只有一条语义：未命中即静默跳过。** 它把「检测」和「按命中的文本分派」
合成一步，命中哪条就跑哪个分支；没命中是界面的众多正常状态之一，不是错误，
所以既不报错也不执行任何分支——因此也不提供「否则」分支。要表达「没领取就点一下」，
把「领取」本身列进 `texts` 即可。

判定命中与否看的是 `_found` 标志而不是文本比较：超时路径会把命中文本写成空串，
若用字符串比较，一条 `equals` 为空的 case 会被当成「否则」意外命中。校验层同样
禁止空 `equals`，两处约束指向同一个语义。

**默认值**：`effective_parameters()` 填充文档化默认值，但不覆盖用户显式值，是引擎执行期
解析的唯一入口。

**两级重试**：动作级（`retries`，界面标签为「失败后重试(次)」，默认 2 次；
失败且还有次数时先 `adb reconnect()` 再等 1 秒）；
任务级（批量模式按 `task_execution_counts`，成功即停，重试前做 App 清理与 ADB 重连）。
动作级重试只挂在 `action_schema.RETRYABLE_TYPES` 中的动作上。
`launch`、`stop`、`back` 和 `swipe` 共用引擎重试逻辑，截图在处理器内重试。
省略 `retries` 或显式写入 `null` 时使用默认的 2 次重试，设为 0 时只执行一次。
自带等待或次数上限的动作一律不提供 `retries`，否则界面上的数字会和实际行为对不上：

- `click` 失败是「超时内没找到目标」，重试等于把 `timeout_seconds` 乘 `retries + 1`；
- `swipe_until` 失败是「滑动 `max_iterations` 次仍没找到」，重试会把用户设的上限乘掉；
- `branch` 的失败来自内部子步骤，重试会把已经跑成功的子步骤再跑一遍；
- `launch` / `stop` / `back` / `swipe` 都是「发一条 ADB 命令就收尾」，
  共用同一个 `retries`；`launch` / `stop` 另有 `wait_seconds`（默认 5 秒），
  在命令之后等系统缓过来——拉起/杀掉进程是异步的，不等就抓 UI 树会读到残留界面；
  `wait` 只被停止请求打断，永远走不到重试分支；`capture_screenshot` 也带
  「失败后重试(次)」，但它在处理器内部重试——截图吞掉失败、从不抛错，
  外层重试没有机会触发。耗尽后只记日志，不让截图问题拖垮整个任务。

**轮询与停止**　`click`、`branch` 和 `swipe_until` 每次定位至少检测一次。
超时设为 0 时只检测一次。检测用时计入超时预算，下一次等待最多用掉剩余时间。
已经开始的 ADB 命令或 OCR 推理仍需自行返回。

`request_stop()` 置位 `threading.Event`，直接唤醒正在等待的引擎。
引擎还在动作前后、轮询期间、发送点击和重连前检查停止状态。
收到请求后，`run()` 捕获 `StopRequested` 并返回 `RunStatus.STOPPED`。

## 4. 运行时流程

**单任务**：`MainWindow` → `QThread` + `TaskWorker` → 准备设备 → `engine.run(task)` → 清理 App →
（按设置）关闭 MuMu → 邮件通知 → 清理旧输出 → `finished(RunResult)`。UI 收到后更新任务状态、
写「今日完成」、刷新状态栏，再由 `_thread_finished()` 收尾。

**OCR 检查与初始化**　`_prepare_run()` 启动 worker 前会检查任务及已展开的嵌套分支。
若其中有动作需要 OCR，但选中的模型尚未下载，界面会提示并拦下运行。
首次识别时，`OnnxOcrClient` 通过 `onnx_session_factory` 创建 CPU 推理会话，
仅在内存中优化模型。同一批任务复用会话。初始化失败会终止本次任务尝试并保留原因，
避免每次轮询都重新加载模型。临时的截屏或识别失败仍按超时设置重试。

**批量比单任务多一次设备体检**：每个任务开始前调 `ensure_device_ready()`，位置在 `task_started`
之前。外部程序会让设备变 `offline`，没有这一步后续任务会全部卡在「准备连接设备」，
且因命中设备级故障而放弃重试，整批剩余部分直接报废。

**「今日完成」的写入点在 UI 侧**：`MainWindow` 收到 `RunStatus.SUCCESS` 后才调 `mark_completed()`，
worker 保持「只执行、不写状态文件」。读取点两个，都只看日历日：

- 执行过滤——「执行全部」把当天已完成的作为 `exclude_task_ids` 传给
  `batch_tasks_to_run()`。该行为固定生效，没有对应设置项；单任务「执行」不做这层过滤。
- 列表标记——`_apply_today_completion_states()` 是双向的：已完成的标「今日已完成」，
  先前标过但现在（被重置或跨天）不算完成的退回「待执行」。它只降级 `completed_today`，
  不碰真实运行结果。

设置页的「任务执行」分页同时容纳执行次数（随「保存」写盘）与完成记录（直接读写记录文件，
因此不受「取消保存」影响）。

**线程模型**：任务执行走 `QThread` + worker；设备探测走 `BackgroundTask`；
OCR 模型下载与 UI 树抓取各有专用 worker；设置页的一次性动作走 `BackgroundTaskOwner`。
主线程只做 UI 刷新。

手动刷新会复用正在进行的设备探测。任务执行期间忽略过期的探测结果，
运行结束后重新检查设备。关闭窗口时等待任务线程和设备探测发出结束信号，
期间保持 Qt 事件循环运行。运行日志每批只追加一次文本，缓冲区空闲时定时器停止。

## 5. 配置

`load_settings()` 做白名单清洗：剔除未知键、类型归一、数值钳制、`mumu_directory` 由
`adb_path` 推导。
写入走 `update_settings()` 这一个读-改-写入口；相对路径由 `resolve_path()` 相对项目根目录解析。

任务文件的 `id` 与文件名一致且全局唯一；`launch`/`stop` 若显式给包名则与任务包名一致。
损坏文件被跳过并记为 `TaskFileError`（UI 提示、邮件附随），其余照常加载；无任何可用任务时
整体报错。

`task_completions.json` 用本地 naive 时间且只比较日历日——用户看到的「今天」就是记录里的日期。
这也是 ruff `DTZ007`/`DTZ011` 对它放行的原因：带时区会让「今日」与用户看到的日期不一致。

## 6. 测试

`tests/` 按层划分，用 `pytest` 运行、`unittest.TestCase` 编写：

| 文件 | 覆盖 |
| --- | --- |
| `test_action_schema.py` | 参数校验、默认值、描述文本 |
| `test_config.py` | 设置清洗、设置读写、任务/动作库加载 |
| `test_adb.py` / `test_ui_tree.py` | ADB 命令构造、设备选择、UI 树解析与文本匹配 |
| `test_mumu.py` | CLI 封装、路径推导、实例准备与关闭 |
| `test_engine.py` | 动作分派、轮询、重试、分支、截图 |
| `test_runtime.py` | 任务重试循环、App 清理、实例锁 |
| `test_package.py` | 发布归档、产物校验与失败回滚 |
| `test_run_log.py` | 日志合并刷新、定时器与文件切换 |
| `test_worker.py` | 单任务/批量 worker 的收尾与设备恢复 |
| `test_services.py` / `test_ocr.py` | 邮件、完成记录、回收站、OCR 下载与识别 |
| `test_ui_*.py` | 窗口编排、页面、编辑器、查看器、共享控件 |

`tests/conftest.py` 在任何 PySide6 导入前设 `QT_QPA_PLATFORM=offscreen`，无显示器也能跑。
`tests/helpers.py` 提供 `sanitized_settings()`、`make_task()` 与 `FakeAdb`：设置一律走真实清洗，
测试拿到的是生产代码同样会拿到的完整字典。

涉及时间的逻辑（引擎轮询、MuMu 等待、任务重试）用可控时钟推进，不真的 sleep，整套跑完在数秒内。

## 7. 扩展落点

| 要加什么 | 改哪里 |
| --- | --- |
| 原子动作 | `action_schema.py` 加 `ParamSpec` → `engine._ACTION_HANDLERS` 登记处理器 → 补测试 |
| 设置项 | `settings_schema.py` 白名单 + `ui/settings.py` 的 `_TOP_LEVEL_FIELDS` 加一条 `_FieldBinding` |
| 运行时状态文件 | 照 `services/task_completions.py`：独立模块 + `sanitize_*()` + 缺失/损坏降级为空 |
| 页面 | `ui/` 下独立模块，由 `main_window` 的 `QStackedWidget` 装配 |
| 业务流程 | 不用改代码——在「任务管理」里编排任务与复合动作 |
