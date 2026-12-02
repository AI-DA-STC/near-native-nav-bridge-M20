#!/bin/bash
# The Aloha's part of the demo, in three steps: aloha/run_aloha.sh [inspect|return|cordon]
#   inspect  (the default) save where it sets off from as its home base, drive to the box (aloha.json) with
#            send_goal.py and dock precisely onto it, then take the arms through the poses taught there with
#            teach_manipulator.sh (manipulator.json) up to the inspection pose (pose 3, the wrists tilted into the box;
#            change PHOTO_POSE when re-teaching moves it), where the wrist cameras photograph the box and its contents
#            are found. The arms stay at the inspection pose: the operator marks the verdict meanwhile.
#   return | cordon   after the verdict (CLEAR or ANOMALY): the arms go home through the poses after the inspection
#            pose. The Aloha stays at the box: it no longer drives back to its home base or to its cordon position
#            (it struggled to find a way back)
# The arms only move once the Aloha has docked. Needs aloha/bridge.sh,
# the robot's navigation, dock.py and start_ms_piper.launch with mode:=1 auto_enable:=true (robot/start_aloha.sh starts
# them). Files go in WAYPOINTS (default demo/waypoints/current, the plan in use); the home base in ALOHA_HOME (default
# demo/waypoints/aloha_home.json, kept across plans: it is where the Aloha stands, not part of a plan). Ctrl+C stops it.
source /opt/ros/foxy/setup.bash
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WAYPOINTS=${WAYPOINTS:-$HERE/../demo/waypoints/current}
ALOHA_HOME=${ALOHA_HOME:-$HERE/../demo/waypoints/aloha_home.json}
PHOTO_POSE=${PHOTO_POSE:-3}
MODE=${1:-inspect}
ARMS=("$WAYPOINTS/manipulator.json" --speed 0.5 --pause 1.0 --photo-pose "$PHOTO_POSE")
trap 'exit 130' INT  # also after send_goal.py, which exits 0 on Ctrl+C

need() {
    if [[ ! -f $1 ]]; then
        echo "No $1${2:+: $2}" >&2
        exit 1
    fi
}

case $MODE in
    inspect)
        need "$WAYPOINTS/aloha.json"
        need "$WAYPOINTS/manipulator.json"
        echo -e "\n=== Aloha: drive to the box ===\n"
        ROS_DOMAIN_ID=1 python3 "$HERE/send_goal.py" "$WAYPOINTS/aloha.json" --dock --home "$ALOHA_HOME"
        echo -e "\n=== Aloha: arms to the inspection pose ===\n"
        "$HERE/run_manipulator.sh" inspect "${ARMS[@]}"
        ;;
    return | cordon)
        need "$WAYPOINTS/manipulator.json"
        echo -e "\n--- ALOHA: arms home ---\n"
        "$HERE/run_manipulator.sh" home "${ARMS[@]}"
        ;;
    *)
        echo "Usage: aloha/run_aloha.sh [inspect|return|cordon]" >&2
        exit 1
        ;;
esac
