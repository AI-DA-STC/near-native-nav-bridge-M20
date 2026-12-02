---
name: dog-bringup
description: Bring up an M20 dog (741 / 665 / 738) — image pull, relays, laptop exports, topic check, localize, nav bridge. Use when a dog's topics are missing or a dog has to join the fleet.
---
Follow README.md "Robot side setup", "Laptop side setup" and "Multi-robot navigation" Step 1. The GUI version is `frontend/server/m20-setup.ts`, with commands in `readme-commands.ts`.

| Dog | IP |
|---|---|
| 741 | 192.168.123.100 |
| 665 | 192.168.123.101 |
| 738 | 192.168.123.103 |

The workstation is 192.168.123.160.

1. `ssh user@<ip>`, `su`, `docker compose up -d nav_cmd_bridge`, `docker compose exec nav_cmd_bridge bash`.
2. `export ROBOT_ID=<id> ROS_DOMAIN_ID=0`, then `ros2 launch nav_cmd_bridge relays.launch.py`.
3. On the laptop: `export ROS_DOMAIN_ID=0 FASTRTPS_DEFAULT_PROFILES_FILE=fastdds_profile.xml`, `source install/setup.bash`.
4. Check the 4 topics `/ODOM_relayed_<id>`, `/GRID_MAP_relayed_<id>`, `/initialpose_relayed_<id>`, `/goal_pose_relayed_<id>`, and `ros2 topic hz /ODOM_relayed_<id>` (~10 Hz).
5. The user localizes in RViz.
6. Start the nav bridge: `ros2 run nav_cmd_bridge nav_cmd_bridge bridge --ip <ip>` with ROBOT_ID set.

An image that shows 8 relay nodes instead of 4 is old: rebuild and push it (README "Build and push").
