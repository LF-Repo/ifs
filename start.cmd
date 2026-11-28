@echo off
rem Mount the iPhone filesystem (drive letter from config.json, default P:)
cd /d "%~dp0"
py -3 ifs.py start
