---
name: aloha-bringup
description: Bring up the Mobile ALOHA — start_aloha.sh on the robot, aloha/bridge.sh on the workstation (ROS_DOMAIN_ID=1), RViz localize. Use when ALOHA topics are missing in the GUI or move_base finds no plan.
---
Follow README_gui.md's ALOHA table. The GUI version is `frontend/server/aloha-setup.ts`.

1. On the robot: `ssh agilex@192.168.123.200`, `bash start_aloha.sh`. This starts the tmux session `aloha`: roscore, cameras, Piper, lidar, base, navigation, stream.launch, dock.py.
2. On the workstation: `export FASTRTPS_DEFAULT_PROFILES_FILE=fastdds_profile.xml`, then `aloha/bridge.sh`. It needs the robot to reach back to the workstation's ROS_IP, and checks that before bridging.
3. `ROS_DOMAIN_ID=1 rviz2 -d frontend/server/rviz/aloha.rviz`. The user sets a 2D Pose Estimate on the ALOHA's own map.

Symptoms:
- `Failed to get a plan` or `Rotate recovery … Cost: -1.00`: the ALOHA isn't localized.
- No map for minutes: the map is uncropped. Use skill `crop-aloha-map`.
