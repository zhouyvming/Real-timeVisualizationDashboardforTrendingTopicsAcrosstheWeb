# 每日热搜抓取与报告生成

这个项目用于自动抓取当天微博和抖音热搜数据（支持每 30 分钟定时更新与实时大屏），并生成与当前项目一致风格的交付物：

- Excel 汇总表
- Word 分析报告
- 离线 HTML 可视化大屏

脚本会按日期输出到 `output/YYYY-MM-DD/`。同一天重复执行成功后会覆盖当天目录；如果抓取或生成失败，会保留当天上一次成功生成的文件。

## 目录说明

- `generate_deliverables.py`
  - 主脚本。负责抓取、清洗、分析和导出，并写入 SQLite。
- `scheduler.py` / `scheduled_job.py`
  - 定时任务管理与定时执行入口（Windows 任务计划程序，默认每 30 分钟更新）。
- `backend/`
  - 后端 API（FastAPI + Uvicorn）：`app.py` 提供接口，`db.py` 负责 SQLite 存储。
- `frontend/`
  - 前端工程（Vite + React）：`npm run dev` 启动开发服务器，自动代理 `/api` 与 `/files` 到后端。
- `package.json`
  - 根启动脚本：`npm run dev` 同时启动前后端。
- `dashboard_server.py`
  - 兼容入口，转发到 `backend.app`（保留旧命令）。
- `templates/dashboard.html`
  - 每日离线可视化大屏的 HTML/CSS/JS 模板，数据通过占位符注入。
- `data/hotsearch.db`
  - SQLite 数据库：实时热榜快照、每日报告摘要、每日去重话题。
- `output/YYYY-MM-DD/`
  - 每天生成的交付物目录（含 `summary.json` 摘要）。
- `data/raw/YYYY-MM-DD/`
  - 每天抓取到的原始页面和中间数据留档。
- `logs/`
  - 定时任务运行日志（自动创建）。
- `tests/`
  - 针对关键运行时逻辑的自动化测试。

## 首次使用

请在项目根目录打开 PowerShell，然后执行下面的命令。

### 1. 创建虚拟环境

```powershell
python -m venv .venv
```

### 2. 激活虚拟环境

```powershell
.venv\Scripts\Activate.ps1
```

如果 PowerShell 提示不允许执行脚本，可以先执行：

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

然后重新打开 PowerShell，再执行激活命令。

### 3. 安装依赖

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
npm install
```

需要本机已安装 Node.js（建议 18+）与 npm。

## 每天使用

以后每天使用时，只需要在项目根目录执行下面两步。

### 1. 激活虚拟环境

```powershell
.venv\Scripts\Activate.ps1
```

### 2. 运行脚本

```powershell
python generate_deliverables.py
```

脚本会自动：

- 按北京时间取当天日期
- 抓取当天实时热搜数据（HTTP 请求失败会自动重试）
- 主监测页不可用时，自动降级到微博/抖音实时热搜接口
- 尝试补充微博热度与分类数据
- 生成当天交付物
- 将原始抓取数据保存到 `data/raw/YYYY-MM-DD/`

查看命令行帮助：

```powershell
python generate_deliverables.py --help
```

## 补跑指定日期

如果漏跑了某一天，可以在脚本后面追加日期参数：

```powershell
python generate_deliverables.py 2026-06-17
```

日期必须使用 `YYYY-MM-DD` 格式。执行成功后会输出到对应日期目录，例如 `output/2026-06-17/`。

注意：补跑依赖公开数据源仍然保留那一天的记录。如果主数据源已经查不到该日期，脚本会报“无可用微博/抖音实时数据”，并且不会删除已有的同日成功结果。

## 前后端分离启动（npm run dev）

架构说明：

- 后端：`backend/app.py`，FastAPI + Uvicorn，默认监听 `http://127.0.0.1:8000`
- 前端：`frontend/`，Vite + React，默认监听 `http://127.0.0.1:5173`
- 前端开发服务器自动把 `/api`、`/files` 代理到后端
- 数据存储：SQLite，文件位置 `data/hotsearch.db`

在项目根目录执行：

```powershell
npm run dev
```

该命令通过 `concurrently` 同时启动后端与前端。打开 `http://127.0.0.1:5173/` 即可看到实时数据大屏。

也可以分别启动：

```powershell
npm run dev:backend    # 只启动 FastAPI（8000）
npm run dev:frontend   # 只启动 Vite + React（5173）
npm run build          # 构建前端生产包到 frontend/dist
```

界面包含：

- 微博 / 抖音实时热榜 TOP 20、热度 TOP 10、主题结构、热词脉冲与可搜索明细表
- 实时热榜每 60 秒自动采集并写入 SQLite，前端每 8 秒同步一次，可点击“立即刷新”
- 归档数据由定时任务每 30 分钟自动更新，大屏自动读取最新交付物
- “立即生成今日报告”按钮：在后台执行完整抓取与导出，并显示运行状态与日志
- 历史交付物列表：直接打开或下载每日 HTML 大屏、Excel、Word
- 定时任务面板：查看执行周期与下次运行时间、修改“每 N 分钟”自动更新、取消任务
- 运行日志：实时查看抓取进度与定时任务日志

常用后端参数（通过模块启动）：

```powershell
# 修改实时热榜采集间隔（秒）
python -m backend.app --interval 30

# 局域网访问（请自行确认网络环境安全）
python -m backend.app --host 0.0.0.0 --port 8000
```

## SQLite 数据存储

数据库文件固定为 `data/hotsearch.db`（自动创建），包含以下表：

- `realtime_batches`：每次实时采集的批次信息（时间、错误、平台计数、主题、热词）
- `realtime_items`：该批次下微博 / 抖音实时热榜明细
- `reports`：每日报告摘要（日期、去重条数、平台条数、来源、生成时间）
- `daily_topics`：每日去重话题明细（平台、标题、记录时间、小时、分类、链接、热度、排名）

实时大屏接口从 SQLite 读取最新快照，定时任务和手动生成都会写入 `reports` 与 `daily_topics`。

## 每 30 分钟自动更新（定时任务）

默认安装为每 30 分钟执行一次，开机状态下自动更新当天报告数据：

```powershell
python scheduler.py install --every 30
python scheduler.py status
```

其他命令：

```powershell
# 修改间隔（重新执行 install 即可覆盖，例如每 15 分钟）
python scheduler.py install --every 15

# 改为每天固定时间执行
python scheduler.py install --time 23:30

# 取消定时任务
python scheduler.py uninstall

# 立即执行一次完整抓取（验证环境）
python scheduler.py run-now
```

- 任务名称：`WeiboDouyinHotSearchAuto`（会自动清理旧的每日任务）
- 执行程序：项目 `.venv` 中的 Python + `scheduled_job.py`
- 运行日志：`logs/scheduler.log`
- 单实例保护：上一轮未结束时自动跳过本轮，不会并发写坏输出
- 安装时会尝试开启“错过计划时间后尽快运行”，电脑休眠/关机后可自动补跑
- 也可以在实时大屏界面的“每日自动归档”面板中修改间隔或取消任务

## 数据源与容错

- 主数据源：`https://vip001.net/news-wire`，提供当天微博/抖音的新记录流，按“平台 + 标题”去重并保留最早记录时间。
- 降级数据源：仅在主数据源抓取失败且补跑日期为当天时启用。
  - 微博：`https://weibo.com/ajax/side/hotSearch`
  - 抖音：`https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/`
  - 降级数据只代表抓取时刻的实时快照，交付物中的“主数据源”列和来源说明会明确标注。
- 微博补充源：`lxw15337674/weibo-trending-hot-history` 的当日小时级归档，用于补充最高热度、分类和排名；抓取失败不影响主流程。
- 网络请求对 429/5xx 和连接异常最多重试 3 次；404 等确定性错误不重试。

## 输出结果

执行成功后，会生成类似目录：

```text
output/
  2026-06-15/
    2026-06-15_微博抖音热搜全天汇总.xlsx
    2026-06-15_微博抖音热搜分析报告.docx
    2026-06-15_微博抖音热搜可视化大屏.html
    数据来源与口径.txt
    charts/
```

如果同一天重复执行成功，脚本会覆盖 `output/当天日期/`。

历史日期目录不会被删除。

如果执行过程中发生网络错误或生成失败，已有的当天成功结果不会被删除。

## 查看 HTML 大屏

生成完成后，直接双击打开当天目录下的 HTML 文件即可：

```text
output/YYYY-MM-DD/YYYY-MM-DD_微博抖音热搜可视化大屏.html
```

这个 HTML 是离线单文件，不需要本地启动 Web 服务。

## 运行测试

如果你想验证脚本逻辑，可以在激活虚拟环境后执行：

```powershell
python -m pytest tests/test_generate_deliverables.py -q
```

## 常见问题

### 1. 抓取失败

如果出现网络错误、超时或目标页面暂时不可访问：

- 脚本会对 429/5xx 与连接异常自动重试 3 次
- 主监测页仍失败时，当天任务会自动尝试微博/抖音实时热搜接口降级
- 先确认当前电脑网络正常，稍后重新执行一次
- 查看 `data/raw/YYYY-MM-DD/` 下是否留下了抓取快照或错误文件（如 `fallback_rows.json`、`weibo_archive_error.txt`）
- 失败不会删除 `output/YYYY-MM-DD/` 中上一次成功生成的交付物

### 2. 当天没有可用数据

如果脚本提示“当天无可用微博/抖音实时数据”，通常表示：

- 当天主数据源暂时没有同步到可用记录
- 或目标页面结构发生变化导致无法解析

建议稍后重试；如果持续失败，需要检查抓取逻辑是否需要更新。

### 3. 微博补充数据缺失

如果主流程成功，但微博热度或补充分类为空：

- 说明当天微博补充源未成功抓取
- 主报告仍会生成
- 但微博增强字段会减少

这不会影响 HTML、Excel、Word 主交付的生成。
