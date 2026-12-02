---
name: run-demo
description: Run or continue the multi-robot mission — demo/run_demo.sh (patrol → formation → approval → sweep → cordon → ALOHA inspect → verdict → return), from the terminal or the Command Center.
---
See README.md "Running the demo".
- `demo/run_demo.sh` calls `scripts/fleet_management.py <mode> --load demo/waypoints/current/<phase>.json` for each phase.
- `FROM=<phase>` continues from a phase. `DETECT=0` turns off detection.
- The GUI runs the same script from `frontend/server/mission-run.ts`.
- Prerequisites: every dog is brought up with its nav bridge running (skill `dog-bringup`), and the ALOHA is bridged and localized (skill `aloha-bringup`).
- Box inspection needs ROBOFLOW_API_KEY and internet access on the workstation.
- Starting the demo moves robots: only the user starts it.
