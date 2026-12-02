---
name: record-routes
description: Record mission waypoints per phase (patrol, formation, sweep, cordon, aloha) with demo/record_waypoints.sh or the GUI's Routes page.
---
See README.md "Recording demo waypoints" and README_gui.md "2. Routes".
- Plans live in `demo/waypoints/<date>/`, and `demo/waypoints/current` points at the one in use.
- A dog's pose comes from `/ODOM_relayed_<id>`; the ALOHA's from `/amcl_pose` on ROS_DOMAIN_ID=1.
- ENTER records, `u` undoes, `c` clears, `w` saves, `n` goes to the next robot.
- `ONLY=`, `APPEND=1` and `WAYPOINTS=` narrow what is recorded.
- The robot is driven by its controller. Claude never drives it.
