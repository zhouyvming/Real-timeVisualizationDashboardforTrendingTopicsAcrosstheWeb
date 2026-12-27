# 每日热搜抓取与报告生成

这个项目用于自动抓取多平台（微博、抖音、百度、头条、B站）实时热搜数据（仅在项目运行期间自动更新，支持实时大屏），并生成与当前项目一致风格的交付物：

- Excel 汇总表
- Word 分析报告
- 离线 HTML 可视化大屏

所有数据统一存储在 SQLite 数据库 `data/hotsearch.db` 中，包括实时热榜、每日报告摘要、每日去重话题以及生成的 HTML / Excel / Word 报告文件；同一天重复执行成功后会更新当天记录，如果抓取或生成失败，会保留当天上一次成功的数据。

## 目录说明

- `generate_deliverables.py`
  - 主脚本。负责抓取、清洗、分析和导出，并写入 SQLite。
- `backend/`
  - 后端 API（FastAPI + Uvicorn）：`app.py` 提供接口与进程内自动更新调度，`db.py` 负责 SQLite 存储，`run.py` 为开发启动入口。
  - 自动更新只在后端进程运行期间生效，停止项目后不会在系统后台继续抓取。
- `frontend/`
  - 前端工程（Vite + React）：`npm run dev` 启动开发服务器，自动代理 `/api` 与 `/files` 到后端。
- `package.json`
  - 根启动脚本：`npm run dev` 同时启动前后端。
- `templates/dashboard.html`
  - 每日离线可视化大屏的 HTML/CSS/JS 模板，数据通过占位符注入。
- `data/hotsearch.db`
  - SQLite 数据库：实时热榜快照、每日报告摘要、每日去重话题、报告文件（HTML / Excel / Word / 口径说明）。
- `logs/`
  - 后端运行日志 `logs/app.log`（自动创建）。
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
- 主监测页不可用时，自动降级到多平台实时热搜接口（微博、抖音、百度、头条、B站）
- 尝试补充微博热度与分类数据
- 生成当天交付物（Excel / Word / 离线 HTML）
- 将抓取结果与报告文件统一写入 `data/hotsearch.db`

查看命令行帮助：

```powershell
python generate_deliverables.py --help
```

## 补跑指定日期

如果漏跑了某一天，可以在脚本后面追加日期参数：

```powershell
python generate_deliverables.py 2026-06-17
```

日期必须使用 `YYYY-MM-DD` 格式。执行成功后结果会写入 `data/hotsearch.db`。

注意：补跑依赖公开数据源仍然保留那一天的记录。如果主数据源已经查不到该日期，脚本会报“无可用实时热搜数据”，并且不会删除已有的同日成功结果。

## 启动方式（前后端分离）

架构说明：

- 后端：`backend/app.py`，FastAPI + Uvicorn，默认监听 `http://127.0.0.1:8000`
- 前端：`frontend/`，Vite + React，默认监听 `http://127.0.0.1:5173`
- 前端开发服务器自动把 `/api`、`/files` 代理到后端
- 数据存储：SQLite，文件位置 `data/hotsearch.db`

### 方式一：前后端分开启动（推荐，使用两个终端）

**终端 1：启动后端（FastAPI，端口 8000）**

```powershell
cd "I:\CursorProject\Real-timeVisualizationDashboardforTrendingTopicsAcrosstheWeb"
npm run dev:backend
```

等价命令：`.venv\Scripts\python.exe -m backend.run`（带热重载）。
如果不需要自动重载，也可以使用 `npm run start:backend`。

**终端 2：启动前端（Vite + React，端口 5173）**

```powershell
cd "I:\CursorProject\Real-timeVisualizationDashboardforTrendingTopicsAcrosstheWeb"
npm run dev:frontend
```

等价命令：`npm run dev --workspace hotsearch-frontend`。

- 建议**先启动后端，再启动前端**。如果先启动前端，启动初期访问 `/api` 会短暂出现 `ECONNREFUSED 8000`，后端就绪后刷新页面即可。
- 如果希望前端自动等待后端健康检查通过后再启动，可使用：

```powershell
npm run dev:frontend:wait
```

- 两个终端都保持运行，浏览器访问 **http://127.0.0.1:5173/**。
- 前后端可分别停止：停止后端后自动抓取立即停止；只停止前端不影响后端运行。
- 后端进程未启动时不会执行任何自动抓取。

### 方式二：一条命令同时启动

在项目根目录执行：

```powershell
npm run dev
```

该命令通过 `concurrently` 同时启动后端与前端，适合本地快速预览。打开 `http://127.0.0.1:5173/` 即可看到实时数据大屏。

### 构建前端

```powershell
npm run build          # 构建前端生产包到 frontend/dist
```

界面包含：

- 多平台实时热榜（微博、抖音、百度、头条、B站，支持平台标签切换）、热度 TOP 10、主题结构、热词脉冲与可搜索明细表
- 实时热榜每 60 秒自动采集并写入 SQLite，前端每 8 秒同步一次，可点击“立即刷新”
- 项目启动后后端立即抓取一次，并在运行期间每 10 分钟自动更新归档数据
- “立即生成今日报告”按钮：在后台执行完整抓取与导出，并显示运行状态与日志
- 运行期自动更新面板：查看下次运行时间、修改“每 N 分钟”、暂停/恢复或立即生成
- 运行日志：实时查看抓取进度与后端运行日志

常用后端参数（通过模块启动）：

```powershell
# 修改实时热榜采集间隔（秒）
python -m backend.app --interval 30

# 修改运行期自动归档间隔（分钟，默认 10）
python -m backend.app --archive-interval 10

# 局域网访问（请自行确认网络环境安全）
python -m backend.app --host 0.0.0.0 --port 8000
```

## SQLite 数据存储

数据库文件固定为 `data/hotsearch.db`（自动创建），包含以下表：

- `realtime_batches`：每次实时采集的批次信息（时间、错误、平台计数、主题、热词）
- `realtime_items`：该批次下各平台实时热榜明细
- `reports`：每日报告摘要（日期、去重条数、平台条数、来源、生成时间）
- `daily_topics`：每日去重话题明细（平台、标题、记录时间、小时、分类、链接、热度、排名）
- `report_files`：每日生成的报告文件内容（HTML、Excel、Word、数据来源与口径说明）

实时大屏接口从 SQLite 读取最新快照与历史报告，自动更新和手动生成都会写入以上数据表，不再生成 `output/` 或 `data/raw/` 目录。

## 项目运行期间自动更新

本项目**不会注册任何 Windows 计划任务或开机自启服务**。只有在你手动启动项目（`npm run dev` 或单独启动后端）时，后端进程内才会执行自动抓取：

- 启动后立即抓取并生成一次当天报告
- 运行期间每 10 分钟自动重新抓取，更新当天交付物与 SQLite
- 实时热榜每 60 秒采集一次并写入 SQLite
- 停止 `npm run dev` / 后端服务后，所有自动抓取立即停止，不会在系统后台继续运行

可在前端“运行期自动更新”面板中修改间隔、暂停/恢复或点击“立即生成今日报告”。上一轮未结束时自动跳过本轮，不会并发写坏输出。

后端启动参数：

```powershell
python -m backend.app --archive-interval 10   # 修改运行期自动归档间隔（分钟，默认 10）
```

## 数据源与容错

- 主数据源：`https://vip001.net/news-wire`，提供当天各平台的新记录流，按“平台 + 标题”去重并保留最早记录时间。
- 实时热榜 / 降级数据源（实时大屏持续采集；主数据源失败且补跑日期为当天时也会自动启用）：
  - 微博：`https://weibo.com/ajax/side/hotSearch`
  - 抖音：`https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/`
  - 百度：`https://top.baidu.com/api/board?platform=pc&tab=realtime`
  - 头条：`https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc`
  - B站：`https://s.search.bilibili.com/main/hotword`
  - 降级数据只代表抓取时刻的实时快照，交付物中的“主数据源”列和来源说明会明确标注。
- 微博补充源：`lxw15337674/weibo-trending-hot-history` 的当日小时级归档，用于补充最高热度、分类和排名；抓取失败不影响主流程。
- 网络请求对 429/5xx 和连接异常最多重试 3 次；404 等确定性错误不重试。

## 报告与交付物存储

执行成功后，Excel / Word / 离线 HTML / 数据来源与口径说明都会以文件内容的形式存入 SQLite 的 `report_files` 表：

- 后端接口：`/files/{日期}/{文件名}`

如果同一天重复执行成功，会更新当天在 SQLite 中的记录；历史日期记录不会被删除。

如果执行过程中发生网络错误或生成失败，SQLite 中已有的当天成功结果不会被删除。

## 查看 HTML 大屏

- 实时大屏：启动前后端后访问 **http://127.0.0.1:5173/**。
- 离线日报大屏：`generate_deliverables.py` 每天生成的 `{日期}_全网热搜可视化大屏.html` 保存在 SQLite 的 `report_files` 表中（不会写到本地 `output/` 目录）。
  - 启动后端后，通过 `http://127.0.0.1:8000/files/{日期}/{日期}_全网热搜可视化大屏.html` 直接在浏览器打开（经前端启动时也可使用 `http://127.0.0.1:5173/files/...`）。
  - 需要本地文件时，可从 SQLite 的 `report_files` 表导出该条记录。

## 运行测试

如果你想验证脚本逻辑，可以在激活虚拟环境后执行：

```powershell
python -m pytest tests -q
```

## 常见问题

### 1. 抓取失败

如果出现网络错误、超时或目标页面暂时不可访问：

- 脚本会对 429/5xx 与连接异常自动重试 3 次
- 主监测页仍失败时，当天任务会自动尝试多平台实时热搜接口降级
- 先确认当前电脑网络正常，稍后重新执行一次
- 查看后端日志 `logs/app.log` 中的抓取与报错信息
- 失败不会删除 SQLite 中上一次成功生成的报告与数据

### 2. 当天没有可用数据

如果脚本提示“当天无可用实时热搜数据”，通常表示：

- 当天主数据源暂时没有同步到可用记录
- 或目标页面结构发生变化导致无法解析

建议稍后重试；如果持续失败，需要检查抓取逻辑是否需要更新。

### 3. 微博补充数据缺失

如果主流程成功，但微博热度或补充分类为空：

- 说明当天微博补充源未成功抓取
- 主报告仍会生成
- 但微博增强字段会减少

这不会影响 HTML、Excel、Word 主交付的生成。
