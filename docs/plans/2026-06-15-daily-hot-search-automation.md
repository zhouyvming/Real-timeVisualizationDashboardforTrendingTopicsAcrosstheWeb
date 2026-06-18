# Daily Hot Search Automation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Turn the current one-off report generator into a daily manual workflow that creates a reusable `.venv`, fetches live same-day hot-search data, and writes deliverables to `output/YYYY-MM-DD/`.

**Architecture:** Keep a single Python entrypoint centered on `generate_deliverables.py`, but split it into clearer runtime, fetching, normalization, export, and validation stages. Reuse the existing chart/report/export logic where possible, add live data fetching plus raw snapshot archiving under `data/raw/YYYY-MM-DD/`, and document the Windows PowerShell workflow for repeated daily use.

**Tech Stack:** Python, requests/HTTP fetching, pandas, openpyxl, python-docx, matplotlib, jieba, wordcloud, unittest/pytest-style focused tests, Windows PowerShell

---

### Task 1: Add focused tests around runtime date handling and output paths

**Files:**
- Create: `i:\CursorProject\新建文件夹\tests\test_generate_deliverables.py`
- Modify: `i:\CursorProject\新建文件夹\generate_deliverables.py`

**Step 1: Write the failing test**

Add tests for small pure helpers that do not require network access:

```python
from pathlib import Path

from generate_deliverables import build_runtime_paths


def test_build_runtime_paths_uses_date_subdirectories(tmp_path):
    runtime = build_runtime_paths(tmp_path, "2026-06-15")
    assert runtime["date"] == "2026-06-15"
    assert runtime["output_dir"] == tmp_path / "output" / "2026-06-15"
    assert runtime["raw_dir"] == tmp_path / "data" / "raw" / "2026-06-15"
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_generate_deliverables.py -k runtime_paths -v`
Expected: FAIL because `build_runtime_paths` does not exist yet.

**Step 3: Write minimal implementation**

Add a pure helper in `generate_deliverables.py`:

```python
def build_runtime_paths(root: Path, date_str: str) -> dict[str, Path | str]:
    return {
        "date": date_str,
        "output_dir": root / "output" / date_str,
        "raw_dir": root / "data" / "raw" / date_str,
    }
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_generate_deliverables.py -k runtime_paths -v`
Expected: PASS

**Step 5: Commit**

Skip commit in this workspace because `i:\CursorProject\新建文件夹` is not a git repository.

### Task 2: Add tests for live-row normalization and same-day filtering

**Files:**
- Modify: `i:\CursorProject\新建文件夹\tests\test_generate_deliverables.py`
- Modify: `i:\CursorProject\新建文件夹\generate_deliverables.py`

**Step 1: Write the failing test**

Add a test proving that live source rows are converted into the current reporting schema and filtered by same-day date plus supported platforms:

```python
def test_normalize_monitor_rows_filters_date_and_platform():
    rows = [
        {"source": "微", "title": "A", "link": "u1", "time": "时间：2026-06-15 08:00:00", "label": "新"},
        {"source": "抖", "title": "B", "link": "u2", "time": "时间：2026-06-15 08:05:00", "label": ""},
        {"source": "百", "title": "C", "link": "u3", "time": "时间：2026-06-15 08:10:00", "label": ""},
        {"source": "微", "title": "D", "link": "u4", "time": "时间：2026-06-14 23:59:59", "label": ""},
    ]
    df = normalize_monitor_rows(rows, "2026-06-15")
    assert list(df["平台"]) == ["微博", "抖音"]
    assert list(df["标题"]) == ["A", "B"]
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_generate_deliverables.py -k normalize_monitor_rows -v`
Expected: FAIL because `normalize_monitor_rows` does not exist yet.

**Step 3: Write minimal implementation**

Extract the existing transformation logic from `load_monitor_data()` into a pure helper:

```python
def normalize_monitor_rows(rows: list[dict], date_str: str) -> pd.DataFrame:
    ...
```

Then make `load_monitor_data()` delegate to this helper.

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_generate_deliverables.py -k normalize_monitor_rows -v`
Expected: PASS

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.

### Task 3: Refactor runtime configuration away from the hard-coded date

**Files:**
- Modify: `i:\CursorProject\新建文件夹\generate_deliverables.py`
- Test: `i:\CursorProject\新建文件夹\tests\test_generate_deliverables.py`

**Step 1: Write the failing test**

Add a test for a small helper that returns today’s date in `YYYY-MM-DD` format:

```python
def test_get_run_date_from_datetime(monkeypatch):
    ...
```

Or, if monkeypatching is awkward, add a helper `format_run_date(dt)` and test that instead.

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_generate_deliverables.py -k run_date -v`
Expected: FAIL because the helper does not exist.

**Step 3: Write minimal implementation**

- Replace the fixed `DATE` constant with a runtime date helper.
- Keep color/style constants unchanged.
- Thread the computed date through fetch, export, and validate functions.

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_generate_deliverables.py -k run_date -v`
Expected: PASS

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.

### Task 4: Implement raw directory creation and same-day output overwrite behavior

**Files:**
- Modify: `i:\CursorProject\新建文件夹\generate_deliverables.py`
- Modify: `i:\CursorProject\新建文件夹\tests\test_generate_deliverables.py`

**Step 1: Write the failing test**

Add a test for a helper that prepares the daily directories:

```python
def test_prepare_daily_dirs_recreates_same_day_output(tmp_path):
    runtime = build_runtime_paths(tmp_path, "2026-06-15")
    runtime["output_dir"].mkdir(parents=True)
    (runtime["output_dir"] / "old.txt").write_text("old", encoding="utf-8")
    prepare_daily_dirs(runtime)
    assert runtime["output_dir"].exists()
    assert runtime["raw_dir"].exists()
    assert not (runtime["output_dir"] / "old.txt").exists()
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_generate_deliverables.py -k prepare_daily_dirs -v`
Expected: FAIL because the helper does not exist yet.

**Step 3: Write minimal implementation**

Add a helper:

```python
def prepare_daily_dirs(runtime: dict[str, Path | str]) -> None:
    ...
```

It should:
- delete `output/YYYY-MM-DD/` if it exists
- create `output/YYYY-MM-DD/`
- create `data/raw/YYYY-MM-DD/`

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_generate_deliverables.py -k prepare_daily_dirs -v`
Expected: PASS

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.

### Task 5: Implement live main-source fetching with raw snapshot persistence

**Files:**
- Modify: `i:\CursorProject\新建文件夹\generate_deliverables.py`
- Modify: `i:\CursorProject\新建文件夹\tests\test_generate_deliverables.py`

**Step 1: Write the failing test**

Add a test for a fetch helper that accepts an injected HTTP function and writes raw JSON:

```python
def test_fetch_monitor_data_writes_raw_snapshot(tmp_path):
    def fake_get(url, timeout=30, headers=None):
        class Response:
            def raise_for_status(self): ...
            def json(self):
                return [{"source": "微", "title": "A", "link": "u1", "time": "时间：2026-06-15 08:00:00", "label": ""}]
            text = '[{"source":"微"}]'
        return Response()
```

Assert that:
- normalized data is returned
- a raw snapshot file is written to `data/raw/YYYY-MM-DD/`

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_generate_deliverables.py -k fetch_monitor_data -v`
Expected: FAIL because the helper does not exist.

**Step 3: Write minimal implementation**

Add a fetch helper with injectable request function:

```python
def fetch_monitor_rows(date_str: str, raw_dir: Path, http_get=requests.get) -> list[dict]:
    ...
```

Requirements:
- fetch current live rows from the chosen source
- save raw response to `raw_dir`
- raise a clear exception on HTTP failure or empty usable data

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_generate_deliverables.py -k fetch_monitor_data -v`
Expected: PASS

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.

### Task 6: Implement optional Weibo enhancement fetching with graceful fallback

**Files:**
- Modify: `i:\CursorProject\新建文件夹\generate_deliverables.py`
- Modify: `i:\CursorProject\新建文件夹\tests\test_generate_deliverables.py`

**Step 1: Write the failing test**

Add one test for successful archive parsing from live text and one for graceful fallback:

```python
def test_parse_weibo_archive_text_extracts_rows():
    text = "# 2026-06-15\n\n<!-- BEGIN -->\n1. [标题](https://x) `社会` - 123\n<!-- END -->"
    df = parse_weibo_archive_text(text)
    assert df.iloc[0]["标题"] == "标题"


def test_build_archive_fallback_returns_empty_frame():
    df = empty_archive_frame()
    assert list(df.columns) == ["标题", "微博分类", "最高热度", "可解析榜单排名", "链接"]
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_generate_deliverables.py -k weibo_archive -v`
Expected: FAIL because the new helpers do not exist.

**Step 3: Write minimal implementation**

- Extract `parse_weibo_archive()` into `parse_weibo_archive_text(text: str)`.
- Add a live fetch wrapper that returns an empty compatible frame on failure.
- Write fetched archive text to `data/raw/YYYY-MM-DD/`.

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_generate_deliverables.py -k weibo_archive -v`
Expected: PASS

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.

### Task 7: Thread runtime directories through chart, Excel, Word, HTML, and validation functions

**Files:**
- Modify: `i:\CursorProject\新建文件夹\generate_deliverables.py`

**Step 1: Write the failing test**

Add a focused smoke-style test that checks generated filenames are placed under the passed daily output directory, not the old fixed `output/` root.

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_generate_deliverables.py -k output_dir -v`
Expected: FAIL because export functions still rely on global paths.

**Step 3: Write minimal implementation**

- Replace `OUT` usage with explicit output-directory parameters.
- Update:
  - `make_charts(...)`
  - `make_excel(...)`
  - `make_word(...)`
  - `make_html(...)`
  - `validate(...)`
- Ensure generated filenames are date-based and written inside `output/YYYY-MM-DD/`.

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_generate_deliverables.py -k output_dir -v`
Expected: PASS

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.

### Task 8: Rewrite the main flow to fetch live data, prepare dirs, and generate daily outputs

**Files:**
- Modify: `i:\CursorProject\新建文件夹\generate_deliverables.py`

**Step 1: Write the failing test**

Add a small integration-style test around a helper such as:

```python
def run_pipeline(root: Path, date_str: str, fetch_monitor=..., fetch_archive=...) -> dict:
    ...
```

The test should inject fake fetchers and assert:
- files are generated under `output/YYYY-MM-DD/`
- raw snapshots are written under `data/raw/YYYY-MM-DD/`

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_generate_deliverables.py -k run_pipeline -v`
Expected: FAIL because no injectable pipeline helper exists.

**Step 3: Write minimal implementation**

Rewrite `main()` to:
- compute today’s date
- build runtime paths
- prepare daily dirs
- fetch live main rows
- normalize rows
- fetch/archive optional Weibo enhancement data
- enrich and export outputs
- write `数据来源与口径.txt`
- print a JSON summary including daily output path

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_generate_deliverables.py -k run_pipeline -v`
Expected: PASS

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.

### Task 9: Add dependency manifest and virtual-environment setup instructions

**Files:**
- Create: `i:\CursorProject\新建文件夹\requirements.txt`
- Create or Modify: `i:\CursorProject\新建文件夹\README.md`

**Step 1: Write the failing test**

No automated unit test. Do a documentation-driven check instead: list the missing dependencies and missing setup instructions before editing.

**Step 2: Run verification to confirm the gap**

Run: `python -c "from pathlib import Path; print(Path('requirements.txt').exists(), Path('README.md').exists())"`
Expected: `False` for missing files or incomplete docs.

**Step 3: Write minimal implementation**

Create `requirements.txt` with the exact runtime dependencies needed by the script.

Create/update `README.md` with:
- how to create `.venv`
- how to activate `.venv` in PowerShell
- how to install dependencies
- how to run the script daily from project root
- where outputs are written
- which HTML file to open
- common failure notes for live fetching

**Step 4: Run verification to confirm it passes**

Run: `python -c "from pathlib import Path; print(Path('requirements.txt').exists(), Path('README.md').exists())"`
Expected: `True True`

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.

### Task 10: Create the `.venv`, install dependencies, and run end-to-end verification

**Files:**
- Modify if needed after verification: `i:\CursorProject\新建文件夹\generate_deliverables.py`
- Modify if needed after verification: `i:\CursorProject\新建文件夹\README.md`
- Modify if needed after verification: `i:\CursorProject\新建文件夹\requirements.txt`

**Step 1: Write the failing check**

Try the documented workflow in a fresh shell and capture the first failing command.

**Step 2: Run verification to confirm the gap**

Run:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python generate_deliverables.py
```

Expected: Any missing dependency, runtime bug, or fetch/data issue appears here.

**Step 3: Write minimal implementation**

Fix only the concrete issues found during the end-to-end run:
- dependency gaps
- PowerShell documentation mismatches
- runtime exceptions
- file path bugs

**Step 4: Run verification to confirm it passes**

Run the same commands again.
Expected:
- `.venv` creates successfully
- dependencies install successfully
- script completes
- output exists at `output/YYYY-MM-DD/`
- HTML file opens manually from disk

**Step 5: Commit**

Skip commit in this workspace because it is not a git repository.
