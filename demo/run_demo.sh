#!/usr/bin/env bash
# Suspicious-item search demo from a plan's waypoints (WAYPOINTS, default demo/waypoints/current: the plan picked
# under Routes in the Command Center, or recorded with demo/record_waypoints.sh). Start every
# robot's bridge first, and for the Aloha what aloha/run_aloha.sh needs. From the sweep on, demo/find_box.py reports the
# box (where demo/assets/box.json has it) once R3 (default 738) has stopped next to it (DETECT=fixed, the default). DETECT=0
# looks for nothing. Every robot sweeps its whole route either way. The Aloha's photos of the box's contents go to the
# Roboflow workflow (aloha/inspect_box.py), which needs ROBOFLOW_API_KEY. Ctrl+C ends the demo: no more waypoints are
# sent, each robot still drives to the one it has, and the Aloha's arms stop where they are.
# The Aloha docks by the box, photographs its contents and holds its arms over it for the operator's verdict: CLEAR
# sends the dogs back to their slots in the line; ANOMALY has the dogs hold the cordon for the people who step in.
# Either way the Aloha takes its arms home and stays at the box.
# FROM=<phase> starts at that phase and skips the ones before it (the Command center's Continue mission): patrol (the
# default), formation (then the plan and its approval), sweep, cordon, inspect (the Aloha), verdict or return (with
# VERDICT=clear, the default, or VERDICT=anomaly: the verdict given before). The phase starts over: a dog sweeps its route
# from its first waypoint again.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WAYPOINTS=${WAYPOINTS:-$HERE/waypoints/current}
INSTRUCTION="Execute a systematic sweep of Zone A to scan for unattended or anomalous items"
R3=${R3:-738}
DETECT=${DETECT:-fixed}
if [[ $DETECT != fixed && $DETECT != 0 ]]; then
    echo "DETECT=$DETECT: use DETECT=fixed (the default) or DETECT=0. The YOLO detector on R3's camera (DETECT=1) is gone" >&2
    exit 1
fi
FROM=${FROM:-patrol}
declare -A ORDER=([patrol]=1 [formation]=2 [sweep]=3 [cordon]=4 [inspect]=5 [verdict]=6 [return]=7)
if [[ -z ${ORDER[$FROM]:-} ]]; then
    echo "FROM=$FROM: use patrol, formation, sweep, cordon, inspect, verdict or return" >&2
    exit 1
fi
VERDICT=${VERDICT:-clear}
if [[ $VERDICT != clear && $VERDICT != anomaly ]]; then
    echo "VERDICT=$VERDICT: use VERDICT=clear (the default) or VERDICT=anomaly" >&2
    exit 1
fi

# How close (m) a dog must get to a waypoint of each phase for it to count as reached
declare -A RADIUS=([patrol]=0.3 [formation]=0.3 [sweep]=0.3 [cordon]=0.3)

runs() {  # whether this run goes through phase $1: FROM is that phase or an earlier one
    (( ORDER[$1] >= ORDER[$FROM] ))
}

fleet() {
    python3 "$HERE/../scripts/fleet_management.py" "$1" --load "$WAYPOINTS/$2.json" --ros-args -p show_box:=${3:-false} \
        -p arrive_radius:=${RADIUS[$2]} &
    pid=$!
}

stop() {
    kill "$pid" 2>/dev/null || true
    wait "$pid" || true
}

for phase in patrol formation sweep cordon; do
    if [[ ! -f $WAYPOINTS/$phase.json ]]; then
        echo "No $WAYPOINTS/$phase.json: record it with demo/record_waypoints.sh $phase" >&2
        exit 1
    fi
done
if [[ ! -f $WAYPOINTS/aloha.json ]]; then
    echo "No $WAYPOINTS/aloha.json: the Aloha's pose at the box, as {\"aloha\": [{\"x\": ..., \"y\": ..., \"yaw\": ...}]}" >&2
    exit 1
fi
if [[ ! -f $WAYPOINTS/manipulator.json ]]; then
    echo "No $WAYPOINTS/manipulator.json: teach the Aloha's arm poses at the box with aloha/teach_manipulator.sh" >&2
    exit 1
fi
trap 'exit 130' INT
trap 'kill $(jobs -p) 2>/dev/null || true; wait' EXIT
if [[ $FROM != patrol ]]; then
    echo "[DEMO] Continuing the mission from ${FROM^}"
fi

# Patrol, then the formation and the plan, until the operator approves one. FROM=formation starts at the formation; a
# denied plan goes back to patrol either way
if runs formation; then
    patrol=$(runs patrol && echo yes || echo no)
    while true; do
        if [[ $patrol == yes ]]; then
            echo -e "\n=== Patrol: type the operator instruction and press ENTER at any time to break the loop ===\n"
            fleet multi-waypoint-patrol patrol
            read -r instruction
            stop
            echo -e "\n[DEMO] Operator: ${instruction:-$INSTRUCTION}"
        fi
        patrol=yes

        echo -e "\n=== Formation: every robot to its slot in the line ===\n"
        fleet single-waypoint formation
        echo "[DEMO] Generating a plan..."
        sleep 5
        # Every dog searches: which one finds the item is not known until it does
        cat <<'EOF'

Plan SR2-01: search zones 1–3 (about 5 min)
R1: Search zone 1 for suss item → secure suss item → return to slot 1 → patrol
R2: Search zone 2 for suss item → secure suss item → return to slot 2 → patrol
R3: Search zone 3 for suss item → secure suss item → return to slot 3 → patrol
ALOHA: Standby → drive to box → scan contents → hold for the verdict → arms home, stays at the box

EOF
        answer=
        until [[ $answer == approve || $answer == deny ]]; do
            read -r -p "Operator approval (approve/deny): " answer
            answer=${answer,,}
        done
        if [[ $answer == approve ]]; then
            break
        fi
        stop
        echo "[DEMO] Plan SR2-01 denied: back to patrolling"
    done

    echo "[DEMO] Plan SR2-01 approved, waiting for every robot to reach its slot"
    wait "$pid"
fi

if runs sweep; then
    echo -e "\n=== Sweep: every robot sweeps its zone ===\n"
    if [[ $DETECT == fixed ]]; then  # the box is reported once R3 stops next to it; every robot sweeps its whole route
        python3 "$HERE/find_box.py" --robot "$R3" &
        fleet multi-waypoint sweep
        wait "$pid"
        echo "[DEMO] R3 found the suspicious item and is locked on to it"
    else  # DETECT=0, nothing to look for: every robot sweeps its whole route
        fleet multi-waypoint sweep
        wait "$pid"
    fi
fi

if runs cordon; then
    echo -e "\n=== Cordon: R1 and R2 cordon off zone 3 ===\n"
    fleet single-waypoint cordon true
    wait "$pid"
    echo "[DEMO] Zone 3 cordoned off"
fi

if runs inspect; then
    echo -e "\n=== Aloha: drive to the box, dock and photograph its contents ===\n"
    # On the Aloha's ROS_DOMAIN_ID (aloha/bridge.sh), only for this command: the fleet stays on its own. In the
    # foreground, so that Ctrl+C also stops the arms
    ROS_DOMAIN_ID=1 WAYPOINTS=$WAYPOINTS "$HERE/../aloha/run_aloha.sh" inspect
    echo "[DEMO] ALOHA at the box: its arms hold the inspection pose until the verdict"
fi

verdict=$VERDICT  # FROM=return: the verdict given before
if runs verdict; then
    echo -e "\n=== Verdict: the operator marks the box's contents ===\n"
    verdict=
    until [[ $verdict == anomaly || $verdict == clear ]]; do
        read -r -p "Operator verdict (anomaly/clear): " verdict
        verdict=${verdict,,}
    done
    echo "[DEMO] Operator verdict: ${verdict^^}"
fi
aloha=0  # the Aloha's exit code: a failure there does not stop the dogs going back
if [[ $verdict == clear ]]; then
    echo -e "\n=== Return to formation: the dogs back to their slots in the line, the ALOHA's arms home ===\n"
    fleet single-waypoint formation true
    ROS_DOMAIN_ID=1 WAYPOINTS=$WAYPOINTS "$HERE/../aloha/run_aloha.sh" return || aloha=$?
    wait "$pid"
    echo "[DEMO] The dogs are back in formation, the ALOHA stays at the box"
else
    echo -e "\n=== Hold the cordon: the ALOHA's arms home, the dogs hold the cordon for the intervention ===\n"
    ROS_DOMAIN_ID=1 WAYPOINTS=$WAYPOINTS "$HERE/../aloha/run_aloha.sh" cordon || aloha=$?
    echo "[DEMO] The dogs hold the cordon for the intervention"
fi
exit "$aloha"
