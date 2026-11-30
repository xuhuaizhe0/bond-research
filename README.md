# 中国城投债信用利差监控与定价研究系统 (V1.5)

面向固收投研的中国城投债信用利差自动拉取、定价拆解、情景测算、历史事件复盘与多端交互平台（支持 **GitHub Pages 公网静态站** 与 **本机动态服务** 两种运行模式）。

---

## 1. GitHub Pages 公网网站部署与日常更新（推荐，无需本机常驻）

本项目已在 `docs/` 目录生成 100% 纯静态交互式网站，并配置了 `.github/workflows/pages.yml` 与 `.gitignore`（自动屏蔽本地 `IFINDACCOUNT.txt` 凭据和原始 Parquet 文件）。

### 首次建仓与发布（只需做一次）
1. 在 GitHub 新建一个仓库（例如 `lgfv-credit-spread`）。
2. 在本目录执行以下命令推送代码（将 URL 替换为你的仓库地址）：
   ```powershell
   git add .
   git commit -m "feat: initial LGFV spread research site"
   git remote add origin https://github.com/<你的用户名>/<仓库名>.git
   git push -u origin main
   ```
3. 在 GitHub 仓库的 **Settings -> Pages -> Source** 选择 **GitHub Actions**（或 `Deploy from a branch` -> `main` / `/docs`），约 30 秒后即可通过 `https://<你的用户名>.github.io/<仓库名>/` 在电脑和手机随时访问。

### 日常收盘后一键更新并发布
直接双击项目根目录的 **`更新并发布到GitHub.bat`**，脚本会自动在本机拉取最新中债曲线与 iFinD `DR007/R007`、重建 `docs/data/` 静态 JSON 并推送到 GitHub 自动发布。

---

## 2. 本机动态研究网站（备选：支持网页内直接点按钮更新）

直接双击 **`启动城投债研究网站.bat`**，或运行：
```powershell
D:\Anaconda\envs\python310\python.exe server.py --port 8080 --open
```

---

## 3. CLI 命令与单元测试

```powershell
# 全量拉取 2015 年至今数据并导出独立简报
D:\Anaconda\envs\python310\python.exe run_update.py --full --start-date 2015-01-01 --export-report data/processed/latest_report.html

# 仅重建静态站点数据 (docs/data/)
D:\Anaconda\envs\python310\python.exe build_static_site.py

# 运行全部单元测试
D:\Anaconda\envs\python310\python.exe -m pytest -v
```
