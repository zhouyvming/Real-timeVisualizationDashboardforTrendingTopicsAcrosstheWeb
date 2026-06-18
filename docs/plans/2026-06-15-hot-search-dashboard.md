# Hot Search Dashboard Implementation Plan

**Goal:** Generate a complete Word report, Excel workbook, and offline HTML dashboard for the 2026-06-14 Weibo and Douyin hot-search data.

**Architecture:** A single Python generator reads the captured public-source files, normalizes and categorizes records, enriches Weibo records from the hourly archive, and emits all deliverables. The HTML embeds normalized JSON and renders charts without network dependencies.

**Tech Stack:** Python, pandas, openpyxl, python-docx, matplotlib, HTML/CSS/JavaScript.

## Tasks

1. Parse and normalize the public-source records.
2. Parse Weibo hourly archive and enrich matching titles.
3. Build aggregate tables, topic categories, keywords, and charts.
4. Generate formatted Excel workbook.
5. Generate formatted Word report.
6. Generate responsive offline HTML dashboard.
7. Validate all files and copy the delivery folder to Desktop.
