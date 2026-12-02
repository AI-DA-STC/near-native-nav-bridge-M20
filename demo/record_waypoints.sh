#!/usr/bin/env bash
# Records the search demo's waypoints by driving each robot with its remote: ENTER in fleet_management saves the
# robot's current pose. Usage: demo/record_waypoints.sh [patrol] [formation] [sweep] [cordon] [aloha] [aloha_cordon]
# (default: the dogs' four). aloha is the Aloha's route to the box (aloha.json; it docks onto the last waypoint),
# aloha_cordon its cordon position (aloha_cordon.json, one waypoint: where it waits after an ANOMALY verdict), both on
# aloha/bridge.sh's ROS_DOMAIN_ID=1 with its pose from /amcl_pose. Its home base is not recorded: aloha/run_aloha.sh
# saves where it sets off from.
# Robot ids: R1, R2, R3 (default 741 665 738) and PATROL_ROBOTS (default all three); files go to WAYPOINTS
# (default demo/waypoints/current, the plan in use: the Command Center's Routes records each session into a new dated
# folder of demo/waypoints instead). ONLY="<ids>" records just those robots and keeps the others' waypoints in the file.
# APPEND=1 adds the new waypoints after the ones each robot already has, e.g. ONLY=738 APPEND=1 ... sweep
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WAYPOINTS=${WAYPOINTS:-$HERE/waypoints/current}
R1=${R1:-741} R2=${R2:-665} R3=${R3:-738}
PATROL_ROBOTS=${PATROL_ROBOTS:-"$R1 $R2 $R3"}

record() {
    local phase=$1 mode=$2 what=$3 robots=()
    shift 3
    for rid; do
        if [[ -z ${ONLY:-} || " $ONLY " == *" $rid "* ]]; then robots+=("$rid"); fi
    done
    if [[ ${#robots[@]} -eq 0 ]]; then
        echo -e "\n=== $phase: none of ONLY=$ONLY takes part, skipped ==="
        return
    fi
    echo -e "\n=== $phase ($mode, R1=$R1 R2=$R2 R3=$R3${APPEND:+, appending}): $what ===\n"
    python3 "$HERE/../scripts/fleet_management.py" "$mode" "${robots[@]}" --record "$WAYPOINTS/$phase.json" \
        ${APPEND:+--append} --ros-args -p show_box:=${SHOW_BOX:-true} ${POSE_TOPIC:+-p pose_topic:=$POSE_TOPIC}
}

trap 'exit 130' INT
mkdir -p "$WAYPOINTS"
[[ $# -gt 0 ]] || set -- patrol formation sweep cordon
for phase; do
    case $phase in
        patrol)    record patrol multi-waypoint-patrol \
                       "each robot's perimeter, ENTER at every corner in order (3 or more, not the first one again)" \
                       $PATROL_ROBOTS ;;
        formation) record formation single-waypoint \
                       "R1, R2, R3 to slots 1, 2, 3 of the horizontal line, ENTER once per robot" "$R1" "$R2" "$R3" ;;
        sweep)     record sweep multi-waypoint \
                       "each robot's sweep of zone 1, 2, 3 in order, ENTER at every waypoint; R3 ends next to the box" \
                       "$R1" "$R2" "$R3" ;;
        cordon)    record cordon single-waypoint \
                       "R1 and R2 to their cordon points around the box, R3 to where it watches the box, ENTER once per robot" \
                       "$R1" "$R2" "$R3" ;;
        # The Aloha's map is not the dogs': no box
        aloha)     ROS_DOMAIN_ID=1 SHOW_BOX=false POSE_TOPIC=/amcl_pose record aloha multi-waypoint \
                       "the Aloha's route to the box, ENTER at every waypoint: the last but one straight in front of the box and facing it, then the dock pose, which it docks onto" aloha ;;
        aloha_cordon)
                   ROS_DOMAIN_ID=1 SHOW_BOX=false POSE_TOPIC=/amcl_pose record aloha_cordon single-waypoint \
                       "the Aloha's cordon position, where it waits with the dogs after an ANOMALY verdict, ENTER once" \
                       aloha ;;
        *)         echo "Unknown phase '$phase': patrol, formation, sweep, cordon, aloha or aloha_cordon" >&2; exit 1 ;;
    esac
done
