@echo off
rem Unmount the drive and stop the forwarder
cd /d "%~dp0"
py -3 ifs.py stop
