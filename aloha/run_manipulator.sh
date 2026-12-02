#!/bin/bash
# Drive the Aloha's arms through the poses saved by teach_manipulator.sh, by sending /master/joint_left and
# /master/joint_right. Usage: aloha/run_manipulator.sh [run|inspect|home] [poses.json] [--speed RAD_PER_S] [--pause S]
# [--photo-pose N] (default run, demo/waypoints/current/manipulator.json, 0.5 rad/s, 1 s, the last pose but one: the
# inspection pose, where both wrist cameras photograph the box). run goes through every pose; inspect up to the
# inspection pose, photographs the box and leaves the arms there; home takes them on from there to the last pose. Needs
# aloha/bridge.sh, and start_ms_piper.launch on the robot with mode:=1 auto_enable:=true. Ctrl+C stops the arms where
# they are.
source /opt/ros/foxy/setup.bash
export ROS_DOMAIN_ID=1
mode=run
if [[ ${1:-} == run || ${1:-} == inspect || ${1:-} == home ]]; then
    mode=$1
    shift
fi
exec python3 "$(dirname "$0")/manipulator.py" "$mode" "$@"
