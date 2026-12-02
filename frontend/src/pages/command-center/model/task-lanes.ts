import type { MissionSnapshot, PhaseId } from '@/shared/api'
import { ROBOT_KEYS, type RobotKey } from '@/shared/config'
import { PHASES } from './phase-track'
import { routeProgress } from './route-progress'

export type LaneCellState = 'done' | 'active' | 'pending' | 'idle' | 'wait' | 'failed' | 'stopped' | 'skipped'

export interface LaneCell {
  /** What the robot does in that phase, as the plan says it */
  text: string
  state: LaneCellState
  /** 0–1 for the active cell */
  progress: number | null
}

export interface Lane {
  robot: RobotKey
  cells: Record<PhaseId, LaneCell>
}

const dogTasks = (n: number): Record<PhaseId, string> => ({
  ready: 'Bring-up',
  patrol: 'Patrol loop',
  formation: `To slot ${n}`,
  approval: 'In slot',
  sweep: `Search zone ${n}`,
  // until the item is found, every dog is to secure it: which one cordons and which one locks on is not known yet
  cordon: 'Secure item',
  inspect: 'Secure item',
  verdict: 'Hold',
  return: `Return to slot ${n}`,
})

/** Each robot's task in each phase, from plan SR2's steps, before the item is found */
const TASKS: Record<RobotKey, Record<PhaseId, string>> = {
  r1: dogTasks(1),
  r2: dogTasks(2),
  r3: dogTasks(3),
  aloha: { ready: 'Ready', patrol: 'Standby', formation: 'Standby', approval: 'Standby', sweep: 'Standby', cordon: 'Waits for cordon', inspect: 'Drive · dock · scan', verdict: 'Hold arms over box', return: 'Arms home · stays at box' },
}

/** Once it is found: the robot that found it stays locked on to it, the others cordon it off. After an ANOMALY verdict
 * the dogs hold the cordon and the ALOHA joins it */
function taskOf(snap: MissionSnapshot, robot: RobotKey, id: PhaseId): string {
  if (id === 'return' && snap.verdict?.value === 'anomaly') return robot === 'aloha' ? 'Arms home · to cordon' : 'Hold cordon'
  const by = snap.detection?.by
  if (!by || robot === 'aloha') return TASKS[robot][id]
  if (robot === by) return id === 'sweep' ? `${TASKS[robot].sweep} · found it` : id === 'cordon' || id === 'inspect' ? 'Locked on item' : TASKS[robot][id]
  return id === 'cordon' ? 'Cordon zone 3' : id === 'inspect' ? 'Hold cordon' : TASKS[robot][id]
}

/** The phases the ALOHA has nothing to do in */
const ALOHA_IDLE: ReadonlySet<PhaseId> = new Set(['patrol', 'formation', 'approval', 'sweep'])

export function taskLanesOf(snap: MissionSnapshot): Lane[] {
  const status = (id: PhaseId) => snap.phases.find((p) => p.id === id)?.status ?? 'pending'
  const reached = (id: PhaseId) => status(id) !== 'pending'
  return ROBOT_KEYS.map((robot) => {
    const facts = snap.robots[robot]
    const cells = Object.fromEntries(
      PHASES.map(({ id }) => {
        let state: LaneCellState
        const phase = status(id)
        if (!facts.inMission) {
          // a role without a robot in this mission: nothing to do in any phase
          state = 'idle'
        } else if (robot === 'aloha' && ALOHA_IDLE.has(id) && phase !== 'skipped') {
          state = reached(id) ? 'idle' : 'pending'
        } else if (robot === 'aloha' && id === 'cordon' && phase !== 'done') {
          // it waits on the dogs from the sweep on: the cordon must be in place before it drives in
          state = phase === 'active' || reached('sweep') ? 'wait' : 'pending'
        } else if (phase === 'failed') {
          state = robot === 'aloha' ? 'failed' : 'done'
        } else if (id === 'ready' && phase === 'active' && facts.bridge === 'disconnected') {
          state = 'failed'
        } else {
          state = phase
        }
        const progress =
          state !== 'active'
            ? null
            : robot === 'aloha'
              ? id === 'inspect'
                ? (routeProgress(facts.route) + (snap.robots.aloha.arms.state === 'holding' ? 1 : snap.robots.aloha.arms.pose / snap.robots.aloha.arms.of)) / 2
                : id === 'return'
                  ? facts.route?.kind === 'return' || facts.route?.kind === 'cordon'
                    ? 0.5 + routeProgress(facts.route) / 2
                    : snap.robots.aloha.arms.state === 'done'
                      ? 0.5
                      : 0
                  : null
              : id === 'return' && snap.verdict?.value === 'anomaly'
                ? null
                : routeProgress(facts.route)
        return [id, { text: facts.inMission ? taskOf(snap, robot, id) : '—', state, progress }]
      }),
    ) as Record<PhaseId, LaneCell>
    return { robot, cells }
  })
}
