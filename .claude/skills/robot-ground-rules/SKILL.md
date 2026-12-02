---
name: robot-ground-rules
description: Rules for touching the real robots (3 M20 dogs, the Mobile ALOHA). Load before any SSH, ROS publish or command that reaches a robot.
---
- Read-only on robots unless the user explicitly asks otherwise. Never move a robot: no goals, cmd_vel, dock or arm commands, UDP nav messages.
- The user localizes the robots in RViz (2D Pose Estimate). Don't publish `/initialpose` yourself.
- Keep `/puppet/joint_*` at 200 Hz.
- Diagnose on the robots with scripts piped over SSH as `python3 -`, so nothing is written on the robot.
- The ALOHA: `ssh agilex@192.168.123.200`. No sshpass in the dev container; use paramiko.
- Never print or commit `frontend/server/robots.json`, `.env` or API keys.
