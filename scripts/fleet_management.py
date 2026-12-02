#!/usr/bin/env python3
"""fleet_management.py — start every robot on its own goal(s) at the same instant.

Modes (first argument):
  single-waypoint        Draw one RViz2 "2D Goal Pose" arrow per robot, in the order the robot ids
                         are given, then press ENTER: all goals are published on /goal_pose_<id> back
                         to back, so every robot sets off together.
  multi-waypoint         Draw each robot's waypoints in order, n + ENTER moves on to the next robot,
                         then ENTER: every robot sets off for its first waypoint together and works
                         through the rest on its own, like `bridge queue`. A robot's next waypoint is
                         sent once its bridge reports on /goal_result_<id> that the robot has finished
                         the current one, or gave up on it after 120 s.
  multi-waypoint-patrol  Like multi-waypoint, but each robot's waypoints must form a closed shape
                         (3 or more, e.g. the corners of a square in order): after its last waypoint
                         a robot drives back to WP1 and loops, until s + ENTER or Ctrl+C.

Every robot runs `nav_cmd_bridge bridge` (plain bridge mode). RViz2's arrows must arrive on
/fleet_goal. No bridge listens there, so drawing an arrow never moves a robot by itself; only ENTER
(or --load) does.
"""

import argparse
import json
import math
import os
import signal
import sys
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.utilities import remove_ros_args
from geometry_msgs.msg import Point, Pose, PoseStamped, PoseWithCovarianceStamped, Quaternion
from nav_msgs.msg import Odometry
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String
from visualization_msgs.msg import Marker, MarkerArray

MODES        = ("single-waypoint", "multi-waypoint", "multi-waypoint-patrol")
ARROW_TOPIC  = "/fleet_goal"
MARKER_TOPIC = "/fleet_goal_markers"
COLORS = [(0.3, 0.6, 1.0), (1.0, 0.6, 0.2), (0.9, 0.3, 0.9), (0.3, 0.9, 0.4)]

# The suspicious box, on the map: demo/assets/box.json (x, y, z, yaw in radians, length and width in metres), shared
# with demo/find_box.py and the Command Center
BOX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "demo", "assets", "box.json")
with open(BOX_FILE) as _f:
    _BOX = json.load(_f)
BOX_POSE = Pose(position=Point(x=float(_BOX["x"]), y=float(_BOX["y"]), z=float(_BOX.get("z", 0.0))),
                orientation=Quaternion(z=math.sin(_BOX["yaw"] / 2), w=math.cos(_BOX["yaw"] / 2)))
BOX_LENGTH_M = float(_BOX["length"])
BOX_WIDTH_M  = float(_BOX["width"])

# Just past the bridge's own 120 s timeout, so its thread for this waypoint has given up first.
WP_TIMEOUT_S = 125.0
ARRIVE_HOLD_S = 2.0
# The bridge sends a goal on 1.3 s after it arrives, then checks it every 1 s: a sooner result is the previous goal's.
STALE_RESULT_S = 1.8


def _quat_to_yaw(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def _describe(goal):
    p = goal.pose.position
    return f"x={p.x:.3f} y={p.y:.3f} yaw={math.degrees(_quat_to_yaw(goal.pose.orientation)):.1f}deg"


def _goal(x, y, yaw):
    goal = PoseStamped()
    goal.header.frame_id = "map"
    goal.pose.position.x, goal.pose.position.y = float(x), float(y)
    goal.pose.orientation.z, goal.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
    return goal


def _waypoint(goal):
    p = goal.pose.position
    return {"x": round(p.x, 3), "y": round(p.y, 3), "yaw": round(_quat_to_yaw(goal.pose.orientation), 3)}


def _read_routes(path):
    with open(path) as f:
        return {rid: [_goal(wp["x"], wp["y"], wp["yaw"]) for wp in route] for rid, route in json.load(f).items()}


# An arrow at the goal plus a text label above it.
def _goal_markers(goal, marker_id, color, text, alpha=1.0):
    arrow = Marker(header=goal.header, ns="arrows", id=marker_id, type=Marker.ARROW, pose=goal.pose)
    arrow.scale.x, arrow.scale.y, arrow.scale.z = 0.6, 0.1, 0.1
    arrow.color.r, arrow.color.g, arrow.color.b = color
    arrow.color.a = alpha
    label = Marker(header=goal.header, ns="labels", id=marker_id, type=Marker.TEXT_VIEW_FACING, text=text)
    label.pose.position.x = goal.pose.position.x
    label.pose.position.y = goal.pose.position.y
    label.pose.position.z = 0.4
    label.pose.orientation.w = 1.0
    label.scale.z = 0.3
    label.color.r = label.color.g = label.color.b = 1.0
    label.color.a = alpha
    return [arrow, label]


def _box_marker():
    box = Marker(ns="box", type=Marker.LINE_STRIP, pose=BOX_POSE)
    box.header.frame_id = "map"
    l, w = BOX_LENGTH_M / 2, BOX_WIDTH_M / 2
    box.points = [Point(x=x, y=y) for x, y in ((l, w), (-l, w), (-l, -w), (l, -w), (l, w))]
    box.scale.x = 0.03
    box.color.r = box.color.g = box.color.a = 1.0
    return box


class SingleWaypointFleet(Node):
    prompt = "Draw one arrow per robot in RViz2, then ENTER to send them all at once (c + ENTER clears)"

    def __init__(self, robot_ids):
        super().__init__("fleet_management")
        self.show_box = self.declare_parameter("show_box", False).value
        self.robot_ids = robot_ids
        self.lock = threading.Lock()
        self.pending = {}  # robot id -> PoseStamped, filled in robot_ids order; guarded by lock
        self.goal_pubs = {rid: self.create_publisher(PoseStamped, f"/goal_pose_{rid}", 10) for rid in robot_ids}
        self.marker_pub = self.create_publisher(MarkerArray, MARKER_TOPIC, 10)
        self.create_subscription(PoseStamped, ARROW_TOPIC, self._arrow_cb, 10)
        # re-sent so a MarkerArray display added later still shows the pending goals
        self.create_timer(1.0, self._publish_markers)

    def command(self, line):
        if line == "c":
            self.clear()
        else:
            self.send_all()

    def _arrow_cb(self, msg):
        with self.lock:
            free = [rid for rid in self.robot_ids if rid not in self.pending]
            if free:
                self.pending[free[0]] = msg
            count = len(self.pending)
        if not free:
            print("[FLEET] Every robot already has a goal: ENTER sends them, c + ENTER clears")
            return
        print(f"[FLEET] Robot {free[0]}: {_describe(msg)} ({count}/{len(self.robot_ids)})")
        self._publish_markers()

    # All or nothing: a robot without an arrow, or without a bridge listening, holds everyone back.
    def send_all(self):
        with self.lock:
            missing = [rid for rid in self.robot_ids if rid not in self.pending]
            deaf = [rid for rid in self.robot_ids if self.goal_pubs[rid].get_subscription_count() == 0]
            goals = None
            if not missing and not deaf:
                goals, self.pending = self.pending, {}
        if missing:
            print(f"[FLEET] Not sent: no arrow yet for robot {', '.join(missing)}")
        if deaf:
            print(f"[FLEET] Not sent: nothing listens on {', '.join('/goal_pose_' + rid for rid in deaf)} "
                  "(is that bridge running, with ROBOT_ID exported?)")
        if goals is None:
            return
        # back to back, so every bridge receives its goal within the same few milliseconds
        for rid in self.robot_ids:
            self.goal_pubs[rid].publish(goals[rid])
        print(f"[FLEET] Sent: robots {', '.join(self.robot_ids)} are starting")
        self._publish_markers()

    def clear(self):
        with self.lock:
            self.pending = {}
        print("[FLEET] Cleared all arrows")
        self._publish_markers()

    # One arrow + robot id per pending goal, coloured per robot.
    def _publish_markers(self):
        arr = MarkerArray(markers=[Marker(action=Marker.DELETEALL)])
        with self.lock:
            goals = dict(self.pending)
        for i, rid in enumerate(self.robot_ids):
            if rid in goals:
                arr.markers += _goal_markers(goals[rid], i, COLORS[i % len(COLORS)], rid)
        if self.show_box:
            arr.markers.append(_box_marker())
        self.marker_pub.publish(arr)


class MultiWaypointFleet(Node):
    def __init__(self, robot_ids, patrol=False, single=False, record=None, append=False):
        super().__init__("fleet_management")
        self.show_box = self.declare_parameter("show_box", False).value
        # --record from a PoseWithCovarianceStamped topic instead of /ODOM_relayed_<id>: the Aloha's /amcl_pose through
        # aloha/bridge.sh, latched there and only published when AMCL updates
        self.pose_topic = self.declare_parameter("pose_topic", "").value
        # A robot within this of its waypoint for ARRIVE_HOLD_S has reached it, whatever its bridge says (0: off)
        self.arrive_radius = self.declare_parameter("arrive_radius", 0.0).value
        self.inside_since = {}
        self.robot_ids = robot_ids
        self.patrol = patrol
        self.min_wps = 3 if patrol else 1  # a patrol loops a closed shape, so it needs a polygon
        self.max_wps = 1 if single else math.inf
        self.record_path = record
        self.append = append  # recorded waypoints go after those already in the file
        # Colours go by this order. With --record the robots already in FILE come first, in its order as --load takes
        # them, so a robot keeps its colour whichever robots are recorded; their routes are drawn dimmed, and so is a
        # robot's own route that --append adds to
        self.color_ids = list(robot_ids)
        self.kept = {}  # robot id -> its route in FILE, drawn dimmed
        if record:
            try:
                saved = _read_routes(record)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                saved = {}
            self.color_ids = list(saved) + [rid for rid in robot_ids if rid not in saved]
            self.kept = {rid: route for rid, route in saved.items() if append or rid not in robot_ids}
        if record:
            self.prompt = ("Drive the current robot to a waypoint, then ENTER records its pose (or draw a 2D Goal Pose "
                           "arrow in RViz2). n + ENTER: next robot, u + ENTER: undo its last waypoint, c + ENTER: "
                           "clear all, w + ENTER: save and exit")
        else:
            self.prompt = ("Draw the current robot's waypoints in RViz2 in order. n + ENTER: next robot, "
                           "u + ENTER: undo its last arrow, c + ENTER: clear all, ENTER: start every robot")
            if patrol:
                self.prompt += ", s + ENTER: stop the patrols"
        self.lock = threading.Lock()  # guards every member below
        self.pending = {rid: [] for rid in robot_ids}  # routes being drawn, not sent yet
        self.current = 0   # index in robot_ids that new waypoints go to
        self.routes = {}   # robot id -> route being driven; removed once finished
        self.next_wp = {}  # robot id -> index in its route of the waypoint being driven to
        self.sent_at = {}  # robot id -> monotonic time that waypoint was sent
        self.laps = {}     # robot id -> patrol lap being driven
        self.stopping = False  # patrol only: robots stop at the waypoint they are driving to
        self.odom = {}     # robot id -> latest pose on /ODOM_relayed_<id>
        self.goal_pubs = {rid: self.create_publisher(PoseStamped, f"/goal_pose_{rid}", 10) for rid in robot_ids}
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        for rid in robot_ids:
            if self.pose_topic:
                self.create_subscription(PoseWithCovarianceStamped, self.pose_topic,
                                         lambda msg, rid=rid: self._odom_cb(rid, msg), latched)
            else:
                self.create_subscription(Odometry, f"/ODOM_relayed_{rid}",
                                         lambda msg, rid=rid: self._odom_cb(rid, msg), 10)
            self.create_subscription(String, f"/goal_result_{rid}",
                                     lambda msg, rid=rid: self._result_cb(rid, msg), 10)
        self.marker_pub = self.create_publisher(MarkerArray, MARKER_TOPIC, 10)
        self.create_subscription(PoseStamped, ARROW_TOPIC, self._arrow_cb, 10)
        # timeouts, and markers re-sent so a MarkerArray display added later still shows the routes
        self.create_timer(1.0, self._tick)

    def command(self, line):
        if line == "n":
            self.next_robot()
        elif line == "u":
            self.undo()
        elif line == "c":
            self.clear()
        elif line == "" and self.record_path:
            self.record()
        elif line == "w" and self.record_path:
            return self.save()
        elif line == "s" and self.patrol:
            self.stop()
        elif line == "":
            self.send_all()
        else:
            print(f"[FLEET] Unknown command '{line}'")

    def _arrow_cb(self, msg):
        with self.lock:
            rid = self.robot_ids[self.current]
            full = len(self.pending[rid]) >= self.max_wps
            if not full:
                self.pending[rid].append(msg)
            count = len(self.pending[rid])
        if full:
            print(f"[FLEET] Robot {rid} already has its waypoint (u + ENTER undoes it, n + ENTER: next robot)")
            return
        print(f"[FLEET] Robot {rid} WP {count}: {_describe(msg)}")
        self._publish_markers()

    def record(self):
        with self.lock:
            rid = self.robot_ids[self.current]
            pose = self.odom.get(rid)
        if pose is None:
            print(f"[FLEET] Not recorded: no pose yet on {self.pose_topic}" if self.pose_topic
                  else f"[FLEET] Not recorded: no odometry yet on /ODOM_relayed_{rid}")
            return
        self._arrow_cb(_goal(pose.position.x, pose.position.y, _quat_to_yaw(pose.orientation)))

    def next_robot(self):
        with self.lock:
            self.current = (self.current + 1) % len(self.robot_ids)
            rid = self.robot_ids[self.current]
            count = len(self.pending[rid])
        print(f"[FLEET] Waypoints now go to robot {rid} ({count} WP so far)")

    def undo(self):
        with self.lock:
            rid = self.robot_ids[self.current]
            dropped = self.pending[rid].pop() if self.pending[rid] else None
            count = len(self.pending[rid])
        if dropped is None:
            print(f"[FLEET] Robot {rid} has no waypoints to undo")
        else:
            print(f"[FLEET] Robot {rid}: dropped WP {count + 1}, {count} left")
        self._publish_markers()

    def clear(self):
        with self.lock:
            self.pending = {rid: [] for rid in self.robot_ids}
            self.current = 0
        print(f"[FLEET] Cleared all waypoints; waypoints go to robot {self.robot_ids[0]}")
        self._publish_markers()

    def save(self):
        with self.lock:
            routes = {rid: [_waypoint(goal) for goal in self.pending[rid]] for rid in self.robot_ids}
        try:
            with open(self.record_path) as f:
                saved = json.load(f)
        except FileNotFoundError:
            saved = {}
        except (OSError, ValueError) as e:
            print(f"[FLEET] Not saved: cannot read {self.record_path}: {e}")
            return False
        if self.append:  # a robot without new waypoints stays short
            routes = {rid: saved.get(rid, []) + route if route else route for rid, route in routes.items()}
        short = [rid for rid, route in routes.items() if len(route) < self.min_wps]
        if short:
            print(f"[FLEET] Not saved: {self._too_few(short)}")
            return False
        kept = [rid for rid in saved if rid not in routes]
        try:
            with open(self.record_path, "w") as f:
                json.dump({**saved, **routes}, f, indent=2)
        except OSError as e:
            print(f"[FLEET] Not saved: {e}")
            return False
        sizes = ", ".join(f"{rid} ({len(route)} WP)" for rid, route in routes.items())
        print(f"[FLEET] Saved {sizes} to {self.record_path}" + (f", kept robot {', '.join(kept)}" if kept else ""))
        return True

    def stop(self):
        with self.lock:
            driving = [rid for rid in self.robot_ids if rid in self.routes]
            self.stopping = bool(driving)
        if driving:
            print(f"[FLEET] Stopping: robot {', '.join(driving)} stop at the waypoint they are driving to")
        else:
            print("[FLEET] No patrol running")

    def load(self, routes):
        wrong = [rid for rid in self.robot_ids if not self.min_wps <= len(routes.get(rid, [])) <= self.max_wps]
        if wrong:
            need = "exactly one" if self.max_wps == 1 else f"at least {self.min_wps}"
            return f"robot {', '.join(wrong)} needs {need} waypoint(s)"
        with self.lock:
            self.pending = {rid: routes[rid] for rid in self.robot_ids}
        return None

    def run(self):
        attempt = 0
        while rclpy.ok() and not self.send_all(report=attempt % 25 == 24):  # says what it waits for every 5 s
            attempt += 1
            time.sleep(0.2)
        while rclpy.ok():
            with self.lock:
                if not self.routes:
                    return
            time.sleep(0.5)

    def _too_few(self, rids):
        if self.patrol:
            return f"robot {', '.join(rids)} has fewer than {self.min_wps} waypoints (a patrol loops a closed shape)"
        return f"no waypoints yet for robot {', '.join(rids)}"

    # All or nothing: a robot without enough waypoints, without a bridge listening, without odometry,
    # or still driving its previous route holds everyone back.
    def send_all(self, report=True):
        with self.lock:
            missing = [rid for rid in self.robot_ids if len(self.pending[rid]) < self.min_wps]
            deaf = [rid for rid in self.robot_ids if self.goal_pubs[rid].get_subscription_count() == 0]
            no_odom = [rid for rid in self.robot_ids if rid not in self.odom]
            busy = [rid for rid in self.robot_ids if rid in self.routes]
            sent = not (missing or deaf or no_odom or busy)
            if sent:
                self.routes, self.pending = self.pending, {rid: [] for rid in self.robot_ids}
                self.current = 0
                now = time.monotonic()
                self.next_wp = {rid: 0 for rid in self.robot_ids}
                self.sent_at = {rid: now for rid in self.robot_ids}
                self.laps = {rid: 1 for rid in self.robot_ids}
                self.stopping = False
                # back to back, so every bridge receives its first waypoint within the same few milliseconds
                for rid in self.robot_ids:
                    self.goal_pubs[rid].publish(self.routes[rid][0])
                sizes = ", ".join(f"{rid} ({len(self.routes[rid])} WP)" for rid in self.robot_ids)
        if not (sent or report):
            return False
        if missing:
            print(f"[FLEET] Not sent: {self._too_few(missing)}")
        if deaf:
            print(f"[FLEET] Not sent: nothing listens on {', '.join('/goal_pose_' + rid for rid in deaf)} "
                  "(is that bridge running, with ROBOT_ID exported?)")
        if no_odom:
            print(f"[FLEET] Not sent: no odometry yet on {', '.join('/ODOM_relayed_' + rid for rid in no_odom)}")
        if busy:
            print(f"[FLEET] Not sent: robot {', '.join(busy)} still driving its route"
                  + (" (s + ENTER stops the patrols)" if self.patrol else ""))
        if sent:
            print(f"[FLEET] Sent: {sizes} are starting")
        self._publish_markers()
        return sent

    def _odom_cb(self, rid, msg):
        with self.lock:
            self.odom[rid] = msg.pose.pose

    def _result_cb(self, rid, msg):
        with self.lock:
            if (rid not in self.routes or msg.data == "SUPERSEDED"
                    or time.monotonic() - self.sent_at[rid] < STALE_RESULT_S):
                return
            self._advance(rid, msg.data)
        self._publish_markers()

    def _tick(self):
        with self.lock:
            now = time.monotonic()
            for rid in [rid for rid in self.routes if now - self.sent_at[rid] > WP_TIMEOUT_S]:
                self._advance(rid, "TIMEOUT")
            for rid in list(self.routes):
                if self.arrive_radius <= 0 or rid not in self.odom or now - self.sent_at[rid] < STALE_RESULT_S:
                    self.inside_since.pop(rid, None)
                    continue
                goal, p = self.routes[rid][self.next_wp[rid]].pose.position, self.odom[rid].position
                if math.hypot(goal.x - p.x, goal.y - p.y) > self.arrive_radius:
                    self.inside_since.pop(rid, None)
                elif now - self.inside_since.setdefault(rid, now) >= ARRIVE_HOLD_S:
                    self.inside_since.pop(rid, None)
                    self._advance(rid, f"ARRIVED (within {self.arrive_radius:.2f} m)")
        self._publish_markers()

    # Caller holds the lock. Sends the robot's next waypoint (a patrol wraps from the last back
    # to WP1), or retires its route once finished or stopped.
    def _advance(self, rid, outcome):
        route, i = self.routes[rid], self.next_wp[rid]
        p = self.odom[rid].position
        print(f"[FLEET] Robot {rid} WP {i + 1}/{len(route)} {outcome} — actual x={p.x:.3f} y={p.y:.3f}")
        if self.stopping or (i + 1 == len(route) and not self.patrol):
            laps = self.laps[rid]
            del self.routes[rid], self.next_wp[rid], self.sent_at[rid], self.laps[rid]
            print(f"[FLEET] Robot {rid} stopped at WP {i + 1}, lap {laps}" if self.patrol
                  else f"[FLEET] Robot {rid} finished its route")
            return
        nxt = (i + 1) % len(route)
        if nxt == 0:
            self.laps[rid] += 1
            print(f"[FLEET] Robot {rid} lap {self.laps[rid]}")
        self.next_wp[rid] = nxt
        self.sent_at[rid] = time.monotonic()
        self.goal_pubs[rid].publish(route[nxt])
        print(f"[FLEET] Robot {rid} → WP {nxt + 1}/{len(route)}: {_describe(route[nxt])}")

    # Per robot, coloured: routes being drawn as numbered arrows joined by a line (closed back to
    # WP1 for a patrol), and what is left of a route being driven, dimmed (all of it for a patrol).
    # With --record, the routes already in FILE are dimmed too: the other robots', and the waypoints --append adds to.
    def _publish_markers(self):
        arr = MarkerArray(markers=[Marker(action=Marker.DELETEALL)])
        with self.lock:
            # (robot, route, first waypoint drawn, how many waypoints from WP1 are dimmed)
            drawn = [(rid, self.kept.get(rid, []) + self.pending[rid], 0, len(self.kept.get(rid, [])))
                     for rid in self.robot_ids]
            drawn += [(rid, list(route), 0, len(route)) for rid, route in self.kept.items() if rid not in self.robot_ids]
            drawn += [(rid, list(self.routes[rid]), 0 if self.patrol else self.next_wp[rid], len(self.routes[rid]))
                      for rid in self.robot_ids if rid in self.routes]
        marker_id = 0
        for rid, route, start, dimmed in drawn:
            color = COLORS[self.color_ids.index(rid) % len(COLORS)]
            for n in range(start, len(route)):
                arr.markers += _goal_markers(route[n], marker_id, color, f"{rid}·{n + 1}", 0.4 if n < dimmed else 1.0)
                marker_id += 1
            corners = route[start:] + (route[:1] if self.patrol and len(route) >= 3 else [])
            if len(corners) >= 2:
                line = Marker(header=route[start].header, ns="routes", id=marker_id, type=Marker.LINE_STRIP)
                line.points = [Point(x=g.pose.position.x, y=g.pose.position.y) for g in corners]
                line.pose.orientation.w = 1.0
                line.scale.x = 0.03
                line.color.r, line.color.g, line.color.b = color
                line.color.a = 0.4 if dimmed >= len(route) else 1.0
                arr.markers.append(line)
                marker_id += 1
        if self.show_box:
            arr.markers.append(_box_marker())
        self.marker_pub.publish(arr)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("robot_ids", nargs="*",
                        help="Robot ids in the order their arrows will be drawn, e.g. 741 665 834 "
                             "(with --load: every robot in FILE by default)")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--record", metavar="FILE",
                        help="Drive each robot to its waypoints instead of drawing them: ENTER records the "
                             "current robot's pose (an RViz2 arrow on /fleet_goal still adds one too), w + ENTER "
                             "saves them to FILE (other robots in FILE are kept, and drawn dimmed meanwhile). "
                             "-p pose_topic:=/amcl_pose takes the pose from that PoseWithCovarianceStamped topic "
                             "instead of /ODOM_relayed_<id> (the Aloha's, on aloha/bridge.sh's ROS_DOMAIN_ID)")
    parser.add_argument("--append", action="store_true",
                        help="With --record: add the waypoints after each robot's waypoints already in FILE")
    source.add_argument("--load", metavar="FILE",
                        help="Send the waypoints saved in FILE by --record as soon as every robot is ready, "
                             "then exit once every robot has finished (a patrol runs until Ctrl+C)")
    args = parser.parse_args(remove_ros_args(sys.argv)[1:])
    try:
        routes = _read_routes(args.load) if args.load else {}
    except (OSError, ValueError, KeyError) as e:
        parser.error(f"cannot read {args.load}: {e}")
    robot_ids = args.robot_ids or list(routes)
    if not robot_ids:
        parser.error("robot ids are required without --load")
    patrol = args.mode == "multi-waypoint-patrol"
    single = args.mode == "single-waypoint"
    if args.append and (not args.record or single):
        parser.error("--append goes with --record, in a multi-waypoint mode")

    rclpy.init(args=sys.argv)
    if single and not (args.record or args.load):
        node = SingleWaypointFleet(robot_ids)
    else:
        node = MultiWaypointFleet(robot_ids, patrol=patrol, single=single, record=args.record, append=args.append)
    problem = node.load(routes) if args.load else None
    if problem:
        rclpy.shutdown()
        sys.exit(f"[FLEET] Not sent: {problem} in {args.load}")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    spin = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    spin.start()
    ids = ", ".join(robot_ids)
    if args.load:
        print(f"[FLEET] {args.mode}: {args.load} goes to robots {ids} once they are ready; "
              f"routes are drawn on {MARKER_TOPIC}")
    elif args.record:
        print(f"[FLEET] {args.mode}: recording robots {ids} in that order into {args.record}; "
              f"waypoints are drawn on {MARKER_TOPIC}, with the file's other routes dimmed")
    else:
        print(f"[FLEET] {args.mode}: arrows on {ARROW_TOPIC} go to robots {ids} in that "
              f"order; pending goals are drawn on {MARKER_TOPIC}")
    if patrol and not args.load:
        print("\n[FLEET] !!! PATROL: mark each robot's waypoints as a CLOSED SHAPE, at least 3, in order around it\n"
              "[FLEET] !!! (e.g. the 4 corners of a square: WP1 → WP2 → WP3 → WP4). After its last waypoint a robot\n"
              "[FLEET] !!! drives straight back to WP1 and loops until s + ENTER or Ctrl+C. Do not repeat WP1 at\n"
              "[FLEET] !!! the end: the closing leg WP4 → WP1 is added for you and drawn in RViz2.")
    try:
        if args.load:
            node.run()
        else:
            while rclpy.ok():
                print(f"\n>>> {node.prompt} <<<\n")
                if node.command(input().strip().lower()):
                    break
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        if rclpy.ok():
            rclpy.shutdown()
        spin.join(5)


if __name__ == "__main__":
    main()
