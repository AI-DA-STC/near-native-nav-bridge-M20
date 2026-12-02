#!/usr/bin/env python3
"""Teach and replay poses of the Aloha's two Piper arms through aloha/bridge.sh:
manipulator.py teach|run|inspect|home [file.json]. teach saves both puppet arms' joint positions (/puppet/joint_left,
/puppet/joint_right) at every ENTER. The others drive the puppet arms through the saved poses with /master/joint_left
and /master/joint_right, which start_ms_piper.launch only follows with mode:=1 auto_enable:=true. Every move starts and
stops gently, from the previous pose (from where the arms are, for the first) at --speed at most. The arms hold the last
pose they were sent once this ends.

At --photo-pose (the inspection pose: the last pose but one by default), both wrist cameras photograph the box, then
inspect_box.py sends the photos to the Roboflow workflow, for what is in the box.
  run      every pose; the arms go on once the photos are in (inspect_box.py works meanwhile)
  inspect  the poses up to the inspection pose; the photos; the box's contents; then the arms stay at the inspection
           pose, until home sends them on
  home     the poses after the inspection pose, from where the arms are: back to the last pose, the home pose

A photo is a frame each wrist camera took once both arms had stopped at the inspection pose, by the stamps of the camera
frames and of the arms' joint states, which are both the ALOHA's clock: the Wi-Fi's delay (the frames reach the laptop
10 s and more after they were taken) only makes the photo arrive later, while the arms wait at the pose for it. Ctrl+C
stops sending: the arms stay where they are. Run with the bridge's ROS_DOMAIN_ID."""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time

import rclpy
from sensor_msgs.msg import CompressedImage, JointState

ARMS = ("left", "right")
RATE = 50  # Hz: commands to each arm while it moves
HOLD_RATE = 5  # Hz: while it holds a pose, the same command again (it holds the last one anyway): less for the Wi-Fi
GRIPPER = 6  # position index of the gripper opening, in m; joint0-5 are in rad
GRIPPER_SPEED = 0.1  # m/s at most
TOLERANCE = 0.05  # rad: how close joint0-5 get to a pose before the pause there
SETTLE_S = 5.0  # longest wait for that
STEADY_RAD = 0.005  # rad: an arm whose joints all stay within this of where they were has stopped...
STEADY_S = 0.3  # ...once that has lasted this long, by its joint states' stamps
BLOCKED_S = 3.0  # kept still this long short of the pose: they stopped there (blocked, or an offset)
ARRIVE_TIMEOUT_S = 30.0  # longest wait at the inspection pose for both arms to have stopped there, as the laptop hears it
# The wrist cameras, throttled JPEGs through aloha/bridge.sh (robot/stream.launch on the robot)
CAMERAS = {"left": "/camera_l/color/image_throttled/compressed", "right": "/camera_r/color/image_throttled/compressed"}
PHOTO_SETTLE_S = 0.5  # a photo is a frame taken at least this long after both arms stopped at the pose
PHOTO_TIMEOUT_S = 60.0  # longest the arms wait at the pose for the photos: the frames reach the laptop 10-15 s late
PHOTO_HOLD_S = 2.0  # run: the arms then hold the pose this much longer, on top of --pause
PHOTO_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "demo", "detections"))
INSPECT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inspect_box.py")
INSPECT_TIMEOUT_S = 100.0  # for its result: the Roboflow workflow's 3 tries of 30 s at most
FRESH_S = 0.5  # older puppet positions are not saved
DEFAULT_FILE = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "demo", "waypoints",
                                             "current", "manipulator.json"))


def spin(node):
    try:
        rclpy.spin(node)
    except BaseException:  # Ctrl+C or shutdown: the main thread ends the script
        pass


def wait_for(latest, topics, timeout=10.0):
    end = time.monotonic() + timeout
    while missing := [t for t in topics if t not in latest]:
        if time.monotonic() > end:
            sys.exit(f"No {' or '.join(missing)}: start aloha/bridge.sh, and start_ms_piper.launch on the robot")
        time.sleep(0.1)


def say(text):
    """A line run_demo.sh's readers (the Command center, demo_gui.py) follow"""
    print(f"[INSPECT] {text}", flush=True)


def stamp_of(msg):
    """The message's stamp in s, on the clock of the machine that published it; 0 when unset"""
    return msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9


class Steady:
    """Since when (by its joint states' stamps, the ALOHA's clock) an arm has kept still: fed every joint state"""

    def __init__(self):
        self.anchor = None  # (joint0-5, stamp) where it last moved
        self.last = 0.0  # the latest stamp

    def update(self, msg):
        joints, stamp = list(msg.position)[:GRIPPER], stamp_of(msg)
        if self.anchor is None or any(abs(a - b) > STEADY_RAD for a, b in zip(joints, self.anchor[0])):
            self.anchor = (joints, stamp)
        self.last = stamp

    def since(self):
        """When it stopped, once it has kept still for STEADY_S; else None"""
        if self.anchor is None or self.last - self.anchor[1] < STEADY_S:
            return None
        return self.anchor[1]


def save(path, poses):
    rows = ",\n".join("    " + json.dumps(pose) for pose in poses)
    with open(path + ".tmp", "w") as f:
        f.write('{\n  "poses": [\n' + rows + "\n  ]\n}\n")
    os.replace(path + ".tmp", path)


def teach(latest, path):
    puppets = [f"/puppet/joint_{arm}" for arm in ARMS]
    wait_for(latest, puppets)
    poses, backed_up = [], False
    print(f"Move the arms to a pose and press ENTER to save it to {path}. u + ENTER drops the last pose, "
          "q + ENTER finishes")
    while True:
        try:
            line = input(f"Pose {len(poses) + 1}: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if line == "q":
            break
        if line == "u":
            if not poses:
                continue
            poses.pop()
            print(f"  Dropped pose {len(poses) + 1}")
        elif line:
            print("  ENTER saves the pose, u + ENTER drops the last one, q + ENTER finishes")
            continue
        else:
            stale = [t for t in puppets if time.monotonic() - latest[t][1] > FRESH_S]
            if stale:
                print(f"  Not saved: nothing on {' or '.join(stale)} for {FRESH_S} s")
                continue
            poses.append({arm: [round(p, 5) for p in latest[f"/puppet/joint_{arm}"][0].position] for arm in ARMS})
            print("  " + "  ".join(f"{arm} [{', '.join(f'{p:.3f}' for p in poses[-1][arm])}]" for arm in ARMS))
        if not backed_up and os.path.exists(path):
            shutil.copyfile(path, path + ".bak")
            print(f"  The previous poses are in {path}.bak")
        backed_up = True
        save(path, poses)
    print(f"{len(poses)} poses in {path}")


def run(node, latest, steady, path, speed, pause, photo_pose, mode):
    with open(path) as f:
        poses = [{arm: [float(p) for p in pose[arm]] for arm in ARMS} for pose in json.load(f)["poses"]]
    if not poses:
        sys.exit(f"No poses in {path}")
    photo_at = photo_pose or max(1, len(poses) - 1)  # the last but one: before the arms go home
    if not 1 <= photo_at <= len(poses):
        sys.exit(f"--photo-pose {photo_pose}: {path} has poses 1 to {len(poses)}")
    if mode == "home" and photo_at == len(poses):
        sys.exit(f"--photo-pose {photo_at} is the last pose in {path}: there is no pose after it to go home through")
    # The poses this mode drives through, numbered as in the file
    first, last = {"run": (1, len(poses)), "inspect": (1, photo_at), "home": (photo_at + 1, len(poses))}[mode]
    wait_for(latest, [f"/puppet/joint_{arm}" for arm in ARMS])
    time.sleep(1.0)  # long enough to hear the master arms, if they publish
    busy = [f"/master/joint_{arm}" for arm in ARMS if f"/master/joint_{arm}" in latest]
    if busy:
        sys.exit(f"{' and '.join(busy)} already have a publisher: the master arms (start_ms_piper.launch mode:=0) "
                 "or another run_manipulator. Restart start_ms_piper.launch with mode:=1 auto_enable:=true")
    current = {arm: list(latest[f"/puppet/joint_{arm}"][0].position) for arm in ARMS}
    for i, pose in enumerate(poses, 1):
        if any(len(pose[arm]) != len(current[arm]) for arm in ARMS):
            sys.exit(f"Pose {i} in {path} does not have the {len(current['left'])} positions of /puppet/joint_*")
    pubs = {arm: node.create_publisher(JointState, f"/master/joint_{arm}", 10) for arm in ARMS}
    time.sleep(0.5)  # for the bridge to subscribe

    def send(pose):
        stamp = node.get_clock().now().to_msg()
        for arm in ARMS:
            n = len(pose[arm])
            msg = JointState(name=[f"joint{j}" for j in range(n)], position=pose[arm], velocity=[0.0] * n,
                             effort=[0.0] * n)
            msg.header.stamp = stamp
            pubs[arm].publish(msg)

    def off(pose):  # the furthest joint0-5 is from the pose, in rad
        return max(abs(p - g) for arm in ARMS
                   for p, g in list(zip(latest[f"/puppet/joint_{arm}"][0].position, pose[arm]))[:GRIPPER])

    def hold(pose, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            send(pose)
            time.sleep(1 / HOLD_RATE)

    if mode == "home" and off(poses[-1]) <= TOLERANCE:
        print(f"Done: the arms are home already, at pose {len(poses)}/{len(poses)}")
        return

    def arrived_at(pose):
        """When both arms stopped at the pose, by their stamps: the ALOHA's clock (0 without stamps). Waits for it,
        holding the pose, as long as the laptop needs to hear it"""
        started = time.monotonic()
        while time.monotonic() < started + ARRIVE_TIMEOUT_S:
            since = [steady[arm].since() for arm in ARMS]
            if None not in since:
                if off(pose) <= TOLERANCE:
                    return max(since)
                if min(steady[arm].last - s for arm, s in zip(ARMS, since)) >= BLOCKED_S:  # stopped short of it
                    print(f"  Still {off(pose):.2f} rad off after {time.monotonic() - started:.0f} s: the arms stopped "
                          f"short of pose {photo_at}, the photos are of where they stopped (is start_ms_piper.launch "
                          "running with mode:=1 auto_enable:=true?)")
                    return max(since)
            send(pose)
            time.sleep(1 / HOLD_RATE)
        # Still moving, as far as the laptop has heard: frames from the latest stamps on
        print(f"  The arms have not kept still at pose {photo_at} in {ARRIVE_TIMEOUT_S:.0f} s: photos from now on")
        return max(steady[arm].last for arm in ARMS)

    def take_photos(pose):
        """Both wrist cameras' first frames taken once the arms had stopped at the pose, which they hold meanwhile:
        the saved JPEGs"""
        say("Taking photos with both wrist cameras")
        started = time.monotonic()
        since = arrived_at(pose)
        heard = time.monotonic()  # when the laptop knew the arms had stopped: the fallback without stamps
        photos = {}
        while len(photos) < len(CAMERAS) and time.monotonic() < started + PHOTO_TIMEOUT_S:
            for side, topic in CAMERAS.items():
                if side in photos or topic not in latest:
                    continue
                msg, arrival = latest[topic]
                if since > 0 and stamp_of(msg) > 0:
                    if stamp_of(msg) >= since + PHOTO_SETTLE_S:
                        photos[side] = msg
                elif arrival >= heard + PHOTO_SETTLE_S + 15.0:  # without stamps: past the Wi-Fi's delay, at worst
                    photos[side] = msg
            send(pose)
            time.sleep(1 / HOLD_RATE)
        os.makedirs(PHOTO_DIR, exist_ok=True)
        stem = time.strftime("contents_%Y%m%d_%H%M%S")
        saved, taken = [], []
        for side, topic in CAMERAS.items():
            if side not in photos:
                say(f"No photo: nothing from the {side} wrist camera ({topic}) taken at the pose, in "
                    f"{PHOTO_TIMEOUT_S:.0f} s. Is robot/stream.launch running on the ALOHA?")
                continue
            saved.append(os.path.join(PHOTO_DIR, f"{stem}_{side}.jpg"))
            with open(saved[-1], "wb") as f:
                f.write(bytes(photos[side].data))
            if since > 0 and stamp_of(photos[side]) > 0:
                taken.append(f"{side} {stamp_of(photos[side]) - since:.1f} s")
        print(f"  Photos in {time.monotonic() - started:.1f} s: {', '.join(saved) or 'none'}"
              + (f" (taken after the arms stopped: {', '.join(taken)})" if taken else ""), flush=True)
        return saved

    inspect = None
    for i in range(first, last + 1):
        pose = poses[i - 1]
        print(f"Pose {i}/{len(poses)}", flush=True)
        duration = 1.5 * max(abs(g - s) / (GRIPPER_SPEED if j == GRIPPER else speed)
                             for arm in ARMS for j, (s, g) in enumerate(zip(current[arm], pose[arm])))
        steps = max(1, math.ceil(duration * RATE))
        start = time.monotonic()
        for k in range(1, steps + 1):
            s = k / steps
            s = s * s * (3 - 2 * s)  # smoothstep: eases in and out, peaking at 1.5x the average speed
            send({arm: [a + (b - a) * s for a, b in zip(current[arm], pose[arm])] for arm in ARMS})
            time.sleep(max(0.0, start + k / RATE - time.monotonic()))
        end = time.monotonic() + SETTLE_S
        while off(pose) > TOLERANCE and time.monotonic() < end:
            send(pose)
            time.sleep(1 / RATE)
        if off(pose) > TOLERANCE and i != photo_at:  # the inspection pose waits longer, in take_photos
            print(f"  Still {off(pose):.2f} rad off after {SETTLE_S:.0f} s: is start_ms_piper.launch running with "
                  "mode:=1 auto_enable:=true?")
        current = pose
        if i == photo_at:
            photos = take_photos(pose)
            if photos:  # the objects in them, found while the arms hold the pose (inspect) or go on (run)
                inspect = subprocess.Popen([sys.executable, INSPECT, *photos])
            if mode == "inspect":
                break
        hold(pose, pause + (PHOTO_HOLD_S if i == photo_at else 0.0))
    if inspect is not None:
        try:
            inspect.wait(INSPECT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            inspect.kill()
            print(f"  inspect_box.py stopped: no result after {INSPECT_TIMEOUT_S:.0f} s")
    if mode == "inspect":
        print(f"Holding: the arms stay at pose {photo_at}/{len(poses)}, the inspection pose, until they are sent home",
              flush=True)
    else:
        print(f"Done: the arms stay at pose {last}/{len(poses)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("teach", "run", "inspect", "home"))
    parser.add_argument("file", nargs="?", default=DEFAULT_FILE, help="poses file (default: %(default)s)")
    parser.add_argument("--speed", type=float, default=0.5, help="fastest a joint moves, rad/s (default: %(default)s)")
    parser.add_argument("--pause", type=float, default=1.0, help="seconds at each pose (default: %(default)s)")
    parser.add_argument("--photo-pose", type=int, default=0,
                        help="the inspection pose, where the wrist cameras photograph the box (default: the last but "
                             "one); home goes on from the pose after it")
    args = parser.parse_args()
    if args.speed <= 0:
        parser.error("--speed must be above 0")

    rclpy.init()
    node = rclpy.create_node("aloha_manipulator")
    latest = {}  # topic -> (latest message, when it arrived)
    steady = {arm: Steady() for arm in ARMS}
    driving = args.mode != "teach"

    def on_puppet(msg, topic, arm):
        latest[topic] = (msg, time.monotonic())
        steady[arm].update(msg)

    for arm in ARMS:
        topic = f"/puppet/joint_{arm}"
        node.create_subscription(JointState, topic, lambda msg, topic=topic, arm=arm: on_puppet(msg, topic, arm), 100)
        if driving:
            node.create_subscription(JointState, f"/master/joint_{arm}",
                                     lambda msg, topic=f"/master/joint_{arm}": latest.update(
                                         {topic: (msg, time.monotonic())}), 1)
    if driving:  # listening from the start, so the photos are taken the moment the arms are there
        for topic in CAMERAS.values():
            node.create_subscription(CompressedImage, topic,
                                     lambda msg, topic=topic: latest.update({topic: (msg, time.monotonic())}), 1)
    threading.Thread(target=spin, args=(node,), daemon=True).start()
    try:
        if args.mode == "teach":
            teach(latest, args.file)
        else:
            run(node, latest, steady, args.file, args.speed, args.pause, args.photo_pose, args.mode)
    except KeyboardInterrupt:
        print("\nStopped: the arms stay where they are")
        sys.exit(130)
    finally:
        try:
            rclpy.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    main()
