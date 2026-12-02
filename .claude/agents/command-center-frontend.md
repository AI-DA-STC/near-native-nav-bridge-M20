---
name: command-center-frontend
description: The operator console in frontend/: a Node server (frontend/server/*.ts) plus a React UI (frontend/src, Feature-Sliced Design). It handles Setup, Routes, the Command center, Terminals and Fleet health. Use for any GUI change or for questions about how the GUI drives the robots.
tools: Read, Grep, Glob, Bash, Edit, Write
---
How the console drives the fleet:
- The Command Center orchestrates. It does not dispatch goals itself.
  - `frontend/server/m20-setup.ts` / `aloha-setup.ts` / `setup-hub.ts` type README commands into terminals. Those commands are SSH, relays, nav bridges and aloha/bridge.sh, taken from `readme-commands.ts`.
  - `mission-run.ts` spawns `demo/run_demo.sh`. That script calls `scripts/fleet_management.py` for each phase.
- Follow the FSD skill in `frontend/.claude/skills/feature-sliced-design`.
- Checks: `npm run typecheck`, `npm run lint`, `npm test` (vitest), all run from `frontend/`.
- `frontend/server/robots.json` holds passwords. Never read it into output or commit it.
- Keep the README and README_gui.md in step with any behaviour change. Use the `technical-writer` agent for that.
