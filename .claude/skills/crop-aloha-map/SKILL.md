---
name: crop-aloha-map
description: Crop a freshly saved ALOHA map so map_server doesn't push 16 MB through the bridge at every start.
---
On the ALOHA, run `python3 crop_map.py <map.yaml>` (from `aloha/robot/crop_map.py`, copied next to start_aloha.sh).
- It keeps the known area plus 2 m and moves the origin, so waypoints stay valid.
- The originals are kept as `.orig`.
- Then restart map_server: in the tmux `navigation` window, Ctrl+C, Up, Enter.

The robot loads the map named in start_aloha.sh's `MAP=`. Check which map is actually in use before cropping.
Ask the user before running anything on the robot (skill `robot-ground-rules`).
