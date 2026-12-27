# 全网实时热搜抓取与可视化大屏展示

这个项目用于自动抓取多平台（微博、抖音、百度、头条、B站）实时热搜数据，并通过实时可视化大屏展示。项目仅在运行期间自动更新，停止服务后不会在后台继续抓取。

所有数据统一存储在 SQLite 数据库 `data/hotsearch.db` 中，包括实时热榜快照与各平台明细。本项目只提供实时大屏，不包含每日报告生成与文件导出功能。

## 目录说明

- `realtime_sources.py`
  - 实时数据源模块。负责微博、抖音、百度、头条、B站五个平台实时热搜接口的抓取、重试、清洗、主题分类与热词统计。
- `backend/`
  - 后端 API（FastAPI + Uvicorn）：`app.py` 提供接口与进程内实时采集线程，`db.py` 负责 SQLite 存储，`run.py` 为开发启动入口。
  - 实时采集只在后端进程运行期间生效，停止项目后不会在系统后台继续抓取。
- `frontend/`
  - 前端工程（Vite + React）：`npm run dev` 启动开发服务器，自动代理 `/api` 到后端。
- `package.json`
  - 根启动脚本：`npm run dev` 同时启动前后端。
- `data/hotsearch.db`
  - SQLite 数据库：实时热榜快照与各平台热榜明细。
- `logs/`
  - 后端运行日志 `logs/app.log`（自动创建）。
- `tests/`
  - 针对实时抓取与后端接口的自动化测试。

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

## 启动方式（前后端分离）

架构说明：

- 后端：`backend/app.py`，FastAPI + Uvicorn，默认监听 `http://127.0.0.1:8000`
- 前端：`frontend/`，Vite + React，默认监听 `http://127.0.0.1:5173`
- 前端开发服务器自动把 `/api` 代理到后端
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
- 前后端可分别停止：停止后端后实时采集立即停止；只停止前端不影响后端运行。
- 后端进程未启动时不会执行任何抓取。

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

- 平台实时概览（实时话题总数与各平台数量、占比）
- 平台实时榜（微博、抖音、百度、头条、B站，支持平台标签切换）
- 平台声量占比、全平台精选 TOP 10、主题热力分布、全球热点态势、热词脉冲
- 实时热榜明细（支持按标题/主题搜索、平台筛选）
- 运行日志：实时查看后端运行日志

实时数据流：

- 实时热榜每 60 秒自动采集并写入 SQLite，前端每 8 秒同步一次，可点击“立即刷新”
- 项目启动后后端立即抓取一次，并在运行期间按采集间隔持续采集
- 页面顶部会显示连接状态与最近一次数据采集时间

常用后端参数（通过模块启动）：

```powershell
# 修改实时热榜采集间隔（秒）
python -m backend.app --interval 30

# 指定监听地址与端口
python -m backend.app --host 127.0.0.1 --port 8000

# 启动后自动打开前端地址
python -m backend.app --open

# 局域网访问（请自行确认网络环境安全）
python -m backend.app --host 0.0.0.0 --port 8000
```

## SQLite 数据存储

数据库文件固定为 `data/hotsearch.db`（自动创建），包含以下表：

- `realtime_batches`：每次实时采集的批次信息（时间、错误、平台计数、主题、热词）
- `realtime_items`：该批次下各平台实时热榜明细

每次采集新增一个批次，自动保留最近 500 个批次；后端启动时会从数据库恢复最近一次成功快照。

## 接口

- `GET /`：服务信息
- `GET /api/health`：健康检查与数据库统计
- `GET /api/realtime`：当前实时快照
- `POST /api/realtime/refresh`：立即刷新一次实时数据
- `GET /api/logs`：后端运行日志（内存缓冲与 `logs/app.log` 尾部）
- `GET /docs`：FastAPI 自动接口文档

## 项目运行期间自动更新

本项目**不会注册任何 Windows 计划任务或开机自启服务**。只有在你手动启动项目（`npm run dev` 或单独启动后端）时，后端进程内才会执行自动抓取：

- 启动后立即抓取一次实时热榜
- 运行期间按采集间隔（默认 60 秒）持续抓取并写入 SQLite
- 停止 `npm run dev` / 后端服务后，采集立即停止，不会在系统后台继续运行
- 单个平台接口失败不会影响其它平台，页面会提示部分数据源异常；整轮抓取失败时保留上一次成功快照

## 数据源与容错

- 微博：`https://weibo.com/ajax/side/hotSearch`
- 抖音：`https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/`
- 百度：`https://top.baidu.com/api/board?platform=pc&tab=realtime`
- 头条：`https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc`
- B站：`https://s.search.bilibili.com/main/hotword`
- 五个平台接口并发抓取，按“平台 + 标题”去重（同题保留较高热度），并根据标题关键词规则生成主题分类与热词。
- 网络请求对 429/5xx 和连接异常最多重试 3 次；404 等确定性错误不重试。

## 运行测试

在激活虚拟环境后执行：

```powershell
python -m pytest tests -q
```

## 常见问题

### 1. 抓取失败或提示部分数据源异常

如果出现网络错误、超时或目标接口暂时不可访问：

- 对 429/5xx 与连接异常会自动重试 3 次
- 单个平台失败时其它平台仍会正常展示，并累计错误信息
- 先确认当前电脑网络正常，稍后点击“立即刷新”或等待下一轮采集
- 查看后端日志 `logs/app.log` 中的抓取与报错信息

### 2. 页面显示连接失败或暂无数据

- 确认后端已在 `http://127.0.0.1:8000` 启动，可访问 `/api/health` 检查
- 首次启动或接口暂时不可用时，等待一轮采集完成后刷新页面
- 若 SQLite 中已有历史快照，后端启动后会先恢复最近一次成功数据

### 3. 实时数据保存在哪里

所有实时快照与明细保存在 `data/hotsearch.db` 的 `realtime_batches` 与 `realtime_items` 表中，不会生成本地 Excel、Word 或离线 HTML 文件。
