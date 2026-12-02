#!/usr/bin/env python3
"""Drive the Aloha through the waypoints in a demo JSON file with move_base, one after another, and exit once
the last is reached: send_goal.py <file.json> [--dock] [--home <home.json>]. The file holds one robot,
{"aloha": [{"x": ..., "y": ..., "yaw": ...}, ...]}, on the Aloha's map.

Each waypoint is reached when move_base says so, at its heading: with --dock, the waypoints before the last are the
approach, the last but one straight in front of the box and facing it, so the base drives straight onto the dock pose.
Without --dock, the last waypoint is reached as soon as the Aloha is within END_XY and END_YAW (its map pose on /tf,
through aloha/bridge.sh): move_base is stopped there rather than left to its slow last turn. With --dock, dock.py on the
robot then puts the base precisely on the last waypoint through /aloha/dock/goal. The last waypoint is the dock pose,
right by the box: if
move_base cannot get there (the box is an obstacle in its costmap, so it may find no plan right up to it), --dock still
asks dock.py, which docks from where the base stands when that is close enough (0.5 m, 0.5 rad) and says how far off it
is when not.

--home saves where the Aloha sets off from, its home base, to home.json in the same format (aloha/run_aloha.sh return
drives it back there), unless it already stands by the route's end (a continued inspection): the home base saved before
stays. Run with the bridge's ROS_DOMAIN_ID. Ctrl+C sends no more waypoints; the Aloha still drives to (or docks onto)
the one it has."""

import json
import math
import os
import sys
import time

import rclpy
import rclpy.time
from actionlib_msgs.msg import GoalID, GoalStatus, GoalStatusArray
from geometry_msgs.msg import PoseStamped
from rclpy.node import Node
from rclpy.utilities import remove_ros_args
from tf2_ros import TransformException
from tf2_ros.buffer import Buffer
from tf2_ros.transform_listener import TransformListener

WP_TIMEOUT_S = 125.0
ACCEPT_TIMEOUT_S = 10.0
STOP_TIMEOUT_S = 5.0  # for move_base to say it stopped, after it was told to
DOCK_TIMEOUT_S = 90.0  # dock.py gives up after 60 s, plus its AMCL refreshes
END_XY, END_YAW = 0.25, 0.25  # m, rad: close enough to the last one (move_base's own xy tolerance is 0.25 m)
HOME_GUARD_M = 1.5  # standing this close to the route's end, the Aloha is not at its home base
POSE_TIMEOUT_S = 10.0  # for its first map pose on /tf
DONE = {GoalStatus.SUCCEEDED, GoalStatus.ABORTED, GoalStatus.REJECTED, GoalStatus.PREEMPTED,
        GoalStatus.RECALLED, GoalStatus.LOST}
NAMES = {v: k for k, v in vars(GoalStatus).items() if k.isupper() and isinstance(v, int)}


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


class AlohaGoal(Node):
    def __init__(self):
        super().__init__("aloha_goal")
        self.goal_pub = self.create_publisher(PoseStamped, "/move_base_simple/goal", 10)
        self.cancel_pub = self.create_publisher(GoalID, "/move_base/cancel", 10)
        self.goals = None  # goal id -> latest move_base status, once move_base has reported
        self.create_subscription(GoalStatusArray, "/move_base/status", self._status_cb, 10)
        self.dock_pub = self.create_publisher(PoseStamped, "/aloha/dock/goal", 10)
        self.docks = {}  # dock goal stamp -> latest status from dock.py
        self.create_subscription(GoalStatus, "/aloha/dock/result", self._dock_cb, 10)
        self.tf = Buffer()
        self.tf_listener = TransformListener(self.tf, self)

    def _status_cb(self, msg):
        self.goals = {**(self.goals or {}), **{s.goal_id.id: s.status for s in msg.status_list}}

    def _dock_cb(self, msg):
        self.docks[(msg.goal_id.stamp.sec, msg.goal_id.stamp.nanosec)] = msg

    def wait(self, condition, timeout=math.inf):
        end = time.monotonic() + timeout
        while rclpy.ok() and time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=0.1)
            result = condition()
            if result is not None:
                return result
        return None

    def pose(self):
        """base_link on the map (x, y, yaw) as TF has it now, or None"""
        try:
            t = self.tf.lookup_transform("map", "base_link", rclpy.time.Time())
        except TransformException:
            return None
        return t.transform.translation.x, t.transform.translation.y, yaw_of(t.transform.rotation)

    def stop_move_base(self, gid):
        """Cancels the goal and waits until move_base says it stopped: only then may dock.py drive"""
        end = time.monotonic() + STOP_TIMEOUT_S
        while time.monotonic() < end:
            self.cancel_pub.publish(GoalID(id=gid))
            if self.wait(lambda: True if self.goals.get(gid) in DONE else None, 1.0):
                return True
        return False


def waypoint(wp):
    goal = PoseStamped()
    goal.header.frame_id = "map"
    goal.pose.position.x, goal.pose.position.y = float(wp["x"]), float(wp["y"])
    goal.pose.orientation.z, goal.pose.orientation.w = math.sin(wp["yaw"] / 2), math.cos(wp["yaw"] / 2)
    return goal


def off(pose, wp):
    """How far the pose is from the waypoint: distance (m), heading error (rad)"""
    return math.hypot(wp["x"] - pose[0], wp["y"] - pose[1]), abs(wrap(wp["yaw"] - pose[2]))


def save_home(node, rid, route, path):
    pose = node.wait(node.pose, POSE_TIMEOUT_S)
    if pose is None:
        print(f"[ALOHA] Robot {rid} home base not saved: no map -> base_link on /tf in {POSE_TIMEOUT_S:.0f} s")
        return
    where = f"x={pose[0]:.3f} y={pose[1]:.3f} yaw={math.degrees(pose[2]):.1f}deg"
    if off(pose, route[-1])[0] < HOME_GUARD_M:
        kept = "the one saved before stays" if os.path.isfile(path) else "none saved yet"
        print(f"[ALOHA] Robot {rid} home base not saved: it sets off from by the route's end ({where}); {kept}")
        return
    with open(path + ".tmp", "w") as f:
        json.dump({rid: [{"x": round(pose[0], 3), "y": round(pose[1], 3), "yaw": round(pose[2], 3)}]}, f, indent=2)
        f.write("\n")
    os.replace(path + ".tmp", path)
    print(f"[ALOHA] Robot {rid} home base saved: {where}")


def dock(node, rid, wp):
    if node.wait(lambda: True if node.dock_pub.get_subscription_count() else None, 5.0) is None:
        sys.exit("[ALOHA] Nothing takes /aloha/dock/goal: restart aloha/bridge.sh, which now bridges it")
    goal = waypoint(wp)
    goal.header.stamp = node.get_clock().now().to_msg()
    key = (goal.header.stamp.sec, goal.header.stamp.nanosec)
    final = lambda: node.docks[key] if key in node.docks and node.docks[key].status != GoalStatus.ACTIVE else None
    print(f"[ALOHA] Robot {rid} docking onto its last WP")
    started = time.monotonic()
    node.dock_pub.publish(goal)
    while (status := node.wait(final, 2.0)) is None:
        waited = time.monotonic() - started
        if key not in node.docks and waited > ACCEPT_TIMEOUT_S:
            sys.exit(f"[ALOHA] No answer from dock.py on the robot within {ACCEPT_TIMEOUT_S:.0f} s: is it running, "
                     "in start_aloha.sh's dock window?")
        if waited > DOCK_TIMEOUT_S:
            sys.exit(f"[ALOHA] Robot {rid} not docked after {DOCK_TIMEOUT_S:.0f} s")
        node.dock_pub.publish(goal)  # again, as an answer can get lost: dock.py answers each time
    if status.status != GoalStatus.SUCCEEDED:
        sys.exit(f"[ALOHA] Robot {rid} docking failed: {status.text}")
    print(f"[ALOHA] Robot {rid} docked: {status.text}")


def main():
    args = remove_ros_args(sys.argv)[1:]
    docking = "--dock" in args
    args = [a for a in args if a != "--dock"]
    home = None
    if "--home" in args:
        i = args.index("--home")
        if i + 1 >= len(args):
            sys.exit(__doc__)
        home = args[i + 1]
        del args[i:i + 2]
    if len(args) != 1:
        sys.exit(__doc__)
    with open(args[0]) as f:
        routes = json.load(f)
    if len(routes) != 1:
        sys.exit(f"[ALOHA] {args[0]} must hold exactly one robot, it holds {', '.join(routes)}")
    rid, route = next(iter(routes.items()))
    if not route:
        sys.exit(f"[ALOHA] {args[0]} has no waypoint for {rid}")

    rclpy.init(args=sys.argv)
    node = AlohaGoal()
    try:
        ready = lambda: True if node.goal_pub.get_subscription_count() and node.goals is not None else None
        if node.wait(ready, 5.0) is None:
            print("[ALOHA] Waiting for move_base on /move_base/status and /move_base_simple/goal (is aloha/bridge.sh "
                  "running, on this ROS_DOMAIN_ID?)")
            node.wait(ready)
        if home:
            save_home(node, rid, route, home)
        started = time.monotonic()
        for n, wp in enumerate(route, 1):
            last = n == len(route)
            known = set(node.goals)
            node.goal_pub.publish(waypoint(wp))
            print(f"[ALOHA] Robot {rid} → WP {n}/{len(route)}: x={wp['x']:.3f} y={wp['y']:.3f} "
                  f"yaw={math.degrees(wp['yaw']):.1f}deg")
            gid = node.wait(lambda: next((g for g in node.goals if g not in known), None), ACCEPT_TIMEOUT_S)
            if gid is None:
                sys.exit(f"[ALOHA] move_base did not take WP {n} within {ACCEPT_TIMEOUT_S:.0f} s")

            def reached():
                if node.goals[gid] in DONE:
                    return "status"
                pose = node.pose() if last and not docking else None
                if pose is not None:
                    d, dyaw = off(pose, wp)
                    if d <= END_XY and dyaw <= END_YAW:
                        return d, dyaw
                return None

            how = node.wait(reached, WP_TIMEOUT_S)
            if isinstance(how, tuple):  # close enough: move_base stops here, rather than turn on the spot
                d, dyaw = how
                if not node.stop_move_base(gid):
                    sys.exit(f"[ALOHA] Robot {rid} at WP {n}/{len(route)}: move_base did not stop when told to")
                print(f"[ALOHA] Robot {rid} WP {n}/{len(route)} SUCCEEDED (close enough: {d:.2f} m and "
                      f"{math.degrees(dyaw):.1f} deg off, move_base stopped there)")
                continue
            state = node.goals[gid] if how else None
            if state != GoalStatus.SUCCEEDED:
                outcome = NAMES[state] if state is not None else f"not reached after {WP_TIMEOUT_S:.0f} s"
                if state is None and not (docking and last) and not node.stop_move_base(gid):
                    sys.exit(f"[ALOHA] Robot {rid} WP {n}/{len(route)} {outcome}, and move_base did not stop when "
                             "told to")
                if docking and last:  # dock.py takes it from here, or says how far off it is
                    print(f"[ALOHA] Robot {rid} WP {n}/{len(route)} not reached by move_base ({outcome}): "
                          "docking onto it from where it stands")
                    break
                sys.exit(f"[ALOHA] Robot {rid} WP {n}/{len(route)} {outcome}")
            print(f"[ALOHA] Robot {rid} WP {n}/{len(route)} SUCCEEDED")
        if docking:
            dock(node, rid, route[-1])
        print(f"[ALOHA] Robot {rid} finished its route in {time.monotonic() - started:.0f} s")
    except KeyboardInterrupt:
        pass
    finally:
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
