#!/bin/bash
export DISPLAY=:0
export XAUTHORITY=/home/pi/.Xauthority
chromium-browser 127.0.0.1:8001 --kiosk

