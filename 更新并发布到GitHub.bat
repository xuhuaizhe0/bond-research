@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/3] 正在增量更新中债曲线与 iFinD 资金面数据...
"D:\Anaconda\envs\python310\python.exe" run_update.py
if errorlevel 1 (
    echo [错误] 数据更新失败，已中止发布。
    pause
    exit /b 1
)

echo [2/3] 正在重建 GitHub Pages 静态站点数据 (docs/)...
"D:\Anaconda\envs\python310\python.exe" build_static_site.py
if errorlevel 1 (
    echo [错误] 静态站点构建失败，已中止发布。
    pause
    exit /b 1
)

echo [3/3] 正在提交并推送至 GitHub...
git add docs .gitignore .github
git diff --cached --quiet
if %errorlevel%==0 (
    echo [提示] 数据无变化，无需推送。
    pause
    exit /b 0
)

for /f "tokens=1-3 delims=/- " %%a in ("%date%") do set TODAY=%%a-%%b-%%c
git commit -m "chore: update LGFV spread data (%TODAY%)"
git push
if errorlevel 1 (
    echo [提示] 推送失败，请先确认已关联 GitHub 远程仓库 (git remote add origin ...) 并完成登录。
    pause
    exit /b 1
)

echo [完成] 已推送至 GitHub，约 30 秒后 GitHub Pages 网站将自动更新生效！
pause
