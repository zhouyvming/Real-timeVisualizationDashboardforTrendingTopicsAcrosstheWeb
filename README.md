# 每日热搜抓取与报告生成

这个项目用于在本地手动执行一次脚本，自动抓取当天微博和抖音热搜数据，并生成与当前项目一致风格的交付物：

- Excel 汇总表
- Word 分析报告
- 离线 HTML 可视化大屏

脚本会按日期输出到 `output/YYYY-MM-DD/`。同一天重复执行成功后会覆盖当天目录；如果抓取或生成失败，会保留当天上一次成功生成的文件。

## 目录说明

- `generate_deliverables.py`
  - 主脚本。负责抓取、清洗、分析和导出。
- `output/YYYY-MM-DD/`
  - 每天生成的交付物目录。
- `data/raw/YYYY-MM-DD/`
  - 每天抓取到的原始页面和中间数据留档。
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
```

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

- 取当天日期
- 抓取当天实时热搜数据
- 尝试补充微博热度与分类数据
- 生成当天交付物
- 将原始抓取数据保存到 `data/raw/YYYY-MM-DD/`

## 补跑指定日期

如果漏跑了某一天，可以在脚本后面追加日期参数：

```powershell
python generate_deliverables.py 2026-06-17
```

日期必须使用 `YYYY-MM-DD` 格式。执行成功后会输出到对应日期目录，例如 `output/2026-06-17/`。

注意：补跑依赖公开数据源仍然保留那一天的记录。如果主数据源已经查不到该日期，脚本会报“无可用微博/抖音实时数据”，并且不会删除已有的同日成功结果。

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

- 先确认当前电脑网络正常
- 稍后重新执行一次
- 查看 `data/raw/YYYY-MM-DD/` 下是否留下了抓取快照或错误文件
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
