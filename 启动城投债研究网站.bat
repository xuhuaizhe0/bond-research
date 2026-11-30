@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动中国城投债定价与信用利差研究网站 (http://127.0.0.1:8080)...
echo 如需停止服务，请直接关闭此窗口。
"D:\Anaconda\envs\python310\python.exe" server.py --host 127.0.0.1 --port 8080 --open
pause
