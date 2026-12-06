@echo off
rem Chime in: opens the host app in its own window (Microsoft Edge in app mode, Chrome if Edge is missing).
rem Camera and mic, or voice and an avatar, onto the stream; talk with the announcers; take control of the line.
rem It works while the dashboard is running, which it is whenever the forge or the broadcast is up.
rem First time: allow camera and microphone when the window asks. Details: README.txt, CHIME IN.
set URL=http://127.0.0.1:8765/host
start "" msedge --app=%URL% --window-size=560,980 2>nul || start "" chrome --app=%URL% --window-size=560,980 2>nul || start "" %URL%
