import { describe, expect, it } from 'vitest'
import { missionCommand } from './mission-run.ts'

/* The line typed into the Mission terminal: run_demo.sh from the start, or from a phase to continue the mission */

describe('missionCommand', () => {
  it('starts run_demo.sh on the plan, with R3’s ID, and reports its exit code', () => {
    expect(missionCommand('demo/run_demo.sh', 'demo/waypoints/p1', '738')).toBe(
      'stty -echo; WAYPOINTS=demo/waypoints/p1 R3=738 DETECT=fixed demo/run_demo.sh; echo "[MISSION] exit $?"; stty echo',
    )
  })
  it('continues it from a phase with FROM=', () => {
    expect(missionCommand('demo/run_demo.sh', 'demo/waypoints/p1', null, 'inspect')).toBe(
      'stty -echo; WAYPOINTS=demo/waypoints/p1 DETECT=fixed FROM=inspect demo/run_demo.sh; echo "[MISSION] exit $?"; stty echo',
    )
  })
  it('continues the return with the verdict given before: ANOMALY sends the ALOHA to its cordon position', () => {
    expect(missionCommand('demo/run_demo.sh', 'demo/waypoints/p1', null, 'return', 'anomaly')).toBe(
      'stty -echo; WAYPOINTS=demo/waypoints/p1 DETECT=fixed FROM=return VERDICT=anomaly demo/run_demo.sh; echo "[MISSION] exit $?"; stty echo',
    )
    // Only the return needs it
    expect(missionCommand('demo/run_demo.sh', 'demo/waypoints/p1', null, 'verdict', 'anomaly')).not.toContain('VERDICT')
  })
})
