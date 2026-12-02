import { describe, expect, it } from 'vitest'
import { continueFromOf, readMission, type OutputLine, type ReadContext } from './mission-output.ts'

/* run_demo.sh's prompts end without a newline and the answer is not echoed: what comes next joins the prompt's line */

const ROLES: Record<string, 'r1' | 'r2' | 'r3'> = { '741': 'r1', '665': 'r2', '738': 'r3' }
const ctx: ReadContext = {
  roleOf: (id) => ROLES[id] ?? null,
  defaultInstruction: 'Execute a systematic sweep of Zone A to scan for unattended or anomalous items',
  imageUrl: (path) => path,
  waypoints: () => 1,
}
const linesOf = (texts: string[]): OutputLine[] => texts.map((text, i) => ({ at: 1000 + i, text }))

// The formation, as the run of 2026-11-23 printed it: R1 stopped short of its slot
const UP_TO_PROMPT = [
  '=== Patrol: type the operator instruction and press ENTER at any time to break the loop ===',
  '',
  '[DEMO] Operator: Execute a systematic sweep of Zone A to scan for unattended or anomalous items',
  '',
  '=== Formation: every robot to its slot in the line ===',
  '',
  '[DEMO] Generating a plan...',
  '[FLEET] Not sent: no odometry yet on /ODOM_relayed_741',
  '',
  'Plan SR2-01: search zones 1–3 (about 5 min)',
  'R1: Search zone 1 for suss item → secure suss item → return to slot 1 → patrol',
  'R2: Search zone 2 for suss item → secure suss item → return to slot 2 → patrol',
  'R3: Search zone 3 for suss item → secure suss item → return to slot 3 → patrol',
  'ALOHA: Standby → drive to box → open lid → scan contents → dock',
  '',
]
const FORMATION_AFTER_PROMPT = [
  'Operator approval (approve/deny): [FLEET] Not sent: no odometry yet on /ODOM_relayed_741',
  '[FLEET] Sent: 741 (1 WP), 665 (1 WP), 738 (1 WP) are starting',
  '[FLEET] Robot 741 WP 1/1 STOPPED SHORT — actual x=2.039 y=0.935',
  '[FLEET] Robot 741 finished its route',
  '[FLEET] Robot 665 WP 1/1 ARRIVED — actual x=3.278 y=1.550',
  '[FLEET] Robot 665 finished its route',
]

describe('readMission: prompts', () => {
  it('a plan waits for approval while it is the unfinished last line', () => {
    const read = readMission(linesOf(UP_TO_PROMPT), 'Operator approval (approve/deny): ', ctx, 0)
    expect(read.awaiting).toBe('approval')
    expect(read.plans.at(-1)).toMatchObject({ id: 'SR2-01', status: 'awaiting' })
  })

  it('it still waits once the formation drive’s output joined the prompt, and that output is read', () => {
    const read = readMission(linesOf([...UP_TO_PROMPT, ...FORMATION_AFTER_PROMPT]), '', ctx, 0)
    expect(read.awaiting).toBe('approval')
    expect(read.plans.at(-1)?.status).toBe('awaiting')
    expect(read.routes['741']).toMatchObject({ kind: 'formation', state: 'finished', last: { wp: 1, outcome: 'aborted' } })
    expect(read.warnings.map((w) => w.id)).not.toContain('fleet-odom-741') // the Sent line cleared it
  })

  it('the reply on the prompt’s line is the answer: approved, and the sweep runs the plan', () => {
    const read = readMission(
      linesOf([...UP_TO_PROMPT, 'Operator approval (approve/deny): [DEMO] Plan SR2-01 approved, waiting for every robot to reach its slot', '', '=== Sweep: every robot sweeps its zone ===']),
      '',
      ctx,
      0,
    )
    expect(read.awaiting).toBeNull()
    expect(read.plans.at(-1)?.status).toBe('executing')
    expect(read.phases.find((p) => p.id === 'approval')?.status).toBe('done')
  })

  it('the verdict prompt, answered on its own line', () => {
    const read = readMission(
      linesOf(['=== Verdict: the operator marks the box’s contents ===', '', 'Operator verdict (anomaly/clear): [DEMO] Operator verdict: CLEAR']),
      '',
      ctx,
      0,
    )
    expect(read.awaiting).toBeNull()
    expect(read.verdict?.value).toBe('clear')
  })
})

describe('readMission: the box R3 reached (demo/find_box.py)', () => {
  const found = (image: string) =>
    readMission(
      linesOf([
        '=== Sweep: every robot sweeps its zone ===',
        '[DETECT] Waiting for robot 738 to stop within 2.0 m of the box at x=1.45 y=6.51',
        `[DETECT] Box found by robot 738 at x=1.45 y=6.51 (map), 1.6 m away, confidence 1.00, image ${image}`,
      ]),
      '',
      ctx,
      0,
    )
  it('with R3’s photo', () => {
    expect(found('/ws/demo/detections/box_20261123_110000_738.jpg').detection).toMatchObject({
      by: 'r3',
      x: 1.45,
      y: 6.51,
      distM: 1.6,
      confidence: 1,
      refinements: 0,
      snapshot: { url: '/ws/demo/detections/box_20261123_110000_738.jpg', path: '/ws/demo/detections/box_20261123_110000_738.jpg' },
    })
  })
  it('without one, when R3’s camera sent no frame', () => {
    expect(found('none').detection?.snapshot).toEqual({ url: '', box: null, path: null })
  })
})

describe('readMission: the ALOHA docks where move_base could not reach (send_goal.py --dock)', () => {
  const run = (last: string[]) =>
    readMission(
      linesOf([
        '=== Aloha: drive to the box, dock and open the lid ===',
        '',
        '=== Aloha: drive to the box ===',
        '',
        '[ALOHA] Robot aloha → WP 1/1: x=1.000 y=2.000 yaw=90.0deg',
        '[ALOHA] Robot aloha WP 1/1 not reached by move_base (ABORTED): docking onto it from where it stands',
        '[ALOHA] Robot aloha docking onto its last WP',
        ...last,
      ]),
      '',
      ctx,
      0,
    )

  it('docks from where it stands, and nothing failed', () => {
    const read = run(['[ALOHA] Robot aloha docked: 1.2 cm and 0.30 deg off, after 1 correction(s)', '[ALOHA] Robot aloha finished its route in 1 s'])
    expect(read.failure).toBeNull()
    expect(read.warnings).toEqual([])
    expect(read.docking).toMatchObject({ state: 'docked' })
    expect(read.routes.aloha).toMatchObject({ state: 'finished', last: { wp: 1, outcome: 'aborted' } })
    expect(read.timeline.map((e) => e.text)).toContain('move_base could not reach WP 1/1 (aborted): docking from where it stands')
  })

  it('reads dock.py’s result whether or not it says how long it took', () => {
    const before = run(['[ALOHA] Robot aloha docked: 2.7 cm and 0.40 deg off, after 3 corrections (the most it makes)'])
    expect(before.docking).toMatchObject({ state: 'docked', attempt: 3, of: 3 })
    expect(before.timeline.map((e) => e.text)).toContain('Docked: 2.7 cm and 0.40 deg off')
    const now = run(['[ALOHA] Robot aloha docked in 9 s: 2.7 cm and 0.44 deg off, after 1 correction(s)'])
    expect(now.docking).toMatchObject({ state: 'docked', attempt: 1, of: 1 })
    expect(now.timeline.map((e) => e.text)).toContain('Docked in 9 s: 2.7 cm and 0.44 deg off')
    expect(now.failure).toBeNull()
  })

  it('fails with dock.py’s reason when it stands too far off to dock', () => {
    const read = run(['[ALOHA] Robot aloha docking failed: 412.0 cm and 37.10 deg off: too far to dock, move_base did not get there'])
    expect(read.docking).toMatchObject({ state: 'failed', reason: 'docking failed: 412.0 cm and 37.10 deg off: too far to dock, move_base did not get there' })
    expect(read.failure).toMatch(/too far to dock/)
  })
})

describe('the ALOHA’s photos of the box', () => {
  // manipulator.py at the last pose but one, then inspect_box.py on the photos while the arms go home
  const PHOTOS = [
    'Pose 4/5',
    '[INSPECT] Taking photos with both wrist cameras',
    '  Photos in 0.7 s: demo/detections/contents_20261124_070334_left.jpg, demo/detections/contents_20261124_070334_right.jpg',
  ]

  it('holds the arms while both wrist cameras take their photos: as long as their frames take to arrive', () => {
    const read = readMission(linesOf(PHOTOS), '', ctx, 0)
    expect(read.arms).toEqual({ pose: 4, of: 5, state: 'holding', holdEndsAt: null })
    expect(read.contents.state).toBe('capturing')
  })

  it('then shows what the tools model found in them, side by side in one image', () => {
    const read = readMission(
      linesOf([...PHOTOS, 'Pose 5/5', '[INSPECT] Box contents: drill 0.91, pliers 0.84; image demo/detections/contents_20261124_070336.jpg']),
      '',
      ctx,
      0,
    )
    expect(read.arms).toMatchObject({ pose: 5, state: 'moving' })
    expect(read.contents).toMatchObject({
      state: 'ready',
      photo: { path: 'demo/detections/contents_20261124_070336.jpg' },
      objects: [
        { label: 'drill', confidence: 0.91, box: null },
        { label: 'pliers', confidence: 0.84, box: null },
      ],
    })
  })

  it('warns when a camera sent nothing, and still shows the other’s photo', () => {
    const read = readMission(
      linesOf([
        ...PHOTOS.slice(0, 2),
        '[INSPECT] No photo: nothing from the left wrist camera (/camera_l/color/image_throttled/compressed) in 10 s. Is robot/stream.launch running on the ALOHA?',
        '[INSPECT] Box contents: nothing found; image demo/detections/contents_20261124_070336.jpg',
      ]),
      '',
      ctx,
      0,
    )
    expect(read.warnings.map((w) => w.text)).toEqual([expect.stringMatching(/^Contents photo: No photo: nothing from the left wrist camera/)])
    expect(read.contents).toMatchObject({ state: 'ready', objects: [] })
  })
})

describe('the ALOHA’s inspection: it holds its arms over the box for the verdict, then goes home or to the cordon', () => {
  const INSPECTION = [
    '=== Aloha: drive to the box, dock and photograph its contents ===',
    '=== Aloha: drive to the box ===',
    '[ALOHA] Robot aloha home base saved: x=-0.031 y=-2.004 yaw=0.1deg',
    '[ALOHA] Robot aloha → WP 1/1: x=5.678 y=1.002 yaw=1.7deg',
    '[ALOHA] Robot aloha WP 1/1 SUCCEEDED (close enough: 0.31 m and 12.0 deg off, move_base stopped there)',
    '[ALOHA] Robot aloha docking onto its last WP',
    '[ALOHA] Robot aloha docked in 9 s: 2.7 cm and 0.44 deg off, after 1 correction(s)',
    '[ALOHA] Robot aloha finished its route in 40 s',
    '=== Aloha: arms to the inspection pose ===',
    'Pose 1/5',
    'Pose 2/5',
    'Pose 3/5',
    '[INSPECT] Taking photos with both wrist cameras',
    '  Photos in 13.2 s: demo/detections/contents_20261130_160000_left.jpg, demo/detections/contents_20261130_160000_right.jpg (taken after the arms stopped: left 0.6 s, right 0.8 s)',
    '[INSPECT] Box contents: wire 0.81; image demo/detections/contents_20261130_160014.jpg',
    'Holding: the arms stay at pose 3/5, the inspection pose, until they are sent home',
    '[DEMO] ALOHA at the box: its arms hold the inspection pose until the verdict',
    '=== Verdict: the operator marks the box’s contents ===',
  ]
  const read = (texts: string[], pending = '') => readMission(linesOf(texts), pending, ctx, 0)
  const status = (r: ReturnType<typeof read>, id: string) => r.phases.find((p) => p.id === id)?.status

  it('docks once close enough, photographs the box, and holds the arms at the inspection pose while the operator decides', () => {
    const r = read(INSPECTION, 'Operator verdict (anomaly/clear): ')
    expect(r.failure).toBeNull()
    expect(r.warnings).toEqual([])
    expect(r.awaiting).toBe('verdict')
    expect(r.arms).toEqual({ pose: 3, of: 5, state: 'holding', holdEndsAt: null })
    expect(r.contents).toMatchObject({ state: 'ready', objects: [{ label: 'wire', confidence: 0.81 }] })
    expect(r.routes.aloha).toMatchObject({ kind: 'aloha', state: 'finished' })
    expect(r.timeline.map((e) => e.text)).toEqual(
      expect.arrayContaining([
        'Home base saved: x=-0.031 y=-2.004 yaw=0.1deg',
        'WP 1/1 reached, close enough: 0.31 m and 12.0 deg off, move_base stopped there',
        'Docked in 9 s: 2.7 cm and 0.44 deg off',
        'Arms hold the inspection pose for the verdict',
      ]),
    )
  })

  it('CLEAR: the dogs back to their slots while the ALOHA takes its arms home and drives back to its home base', () => {
    const r = read([
      ...INSPECTION,
      'Operator verdict (anomaly/clear): [DEMO] Operator verdict: CLEAR',
      '=== Return to formation: every robot back to its slot in the line, the ALOHA to its home base ===',
      '[FLEET] Sent: 741 (1 WP), 665 (1 WP), 738 (1 WP) are starting',
      '--- ALOHA: arms home ---',
      'Pose 4/5',
      'Pose 5/5',
      'Done: the arms stay at pose 5/5',
      '--- ALOHA: to its home base ---',
      '[ALOHA] Robot aloha → WP 1/1: x=-0.031 y=-2.004 yaw=0.1deg',
      '[FLEET] Robot 741 WP 1/1 ARRIVED — actual x=2.039 y=0.935',
      '[ALOHA] Robot aloha WP 1/1 SUCCEEDED (close enough: 0.18 m and 6.0 deg off, move_base stopped there)',
      '[ALOHA] Robot aloha finished its route in 31 s',
    ])
    expect(r.verdict?.value).toBe('clear')
    expect([status(r, 'verdict'), status(r, 'return')]).toEqual(['done', 'active'])
    expect(r.arms).toMatchObject({ pose: 5, of: 5, state: 'done' })
    expect(r.routes.aloha).toMatchObject({ kind: 'return', state: 'finished', reached: 1 })
    expect(r.routes['741']).toMatchObject({ kind: 'return', last: { wp: 1, outcome: 'succeeded' } })
    expect(r.timeline.map((e) => e.text)).toContain('To its home base')
    expect(r.failure).toBeNull()
  })

  it('ANOMALY: the ALOHA takes its arms home and drives to its cordon position; the dogs hold the cordon', () => {
    const r = read([
      ...INSPECTION,
      'Operator verdict (anomaly/clear): [DEMO] Operator verdict: ANOMALY',
      '=== Return to the cordon: the ALOHA to its cordon position, the dogs hold the cordon for the intervention ===',
      'Pose 4/5',
      'Pose 5/5',
      'Done: the arms stay at pose 5/5',
      '[ALOHA] Robot aloha → WP 1/1: x=3.000 y=-1.000 yaw=90.0deg',
    ])
    expect(r.verdict?.value).toBe('anomaly')
    expect(status(r, 'return')).toBe('active')
    expect(r.routes.aloha).toMatchObject({ kind: 'cordon', state: 'driving', target: 1 })
    expect(r.timeline.map((e) => e.text)).toContain('To its cordon position')
  })

  it('without a cordon position the ALOHA stays at the box, its arms home: a warning, not a failure', () => {
    const r = read([
      '[DEMO] No aloha_cordon.json in the plan: after an ANOMALY verdict the ALOHA stays at the box (record its cordon position on Routes, or with demo/record_waypoints.sh aloha_cordon)',
      ...INSPECTION,
      'Operator verdict (anomaly/clear): [DEMO] Operator verdict: ANOMALY',
      '=== Return to the cordon: the ALOHA to its cordon position, the dogs hold the cordon for the intervention ===',
      'Done: the arms stay at pose 5/5',
      '[ALOHA] Robot aloha stays at the box: no aloha_cordon.json in the plan, its cordon position (record it on Routes, or with demo/record_waypoints.sh aloha_cordon)',
      '[DEMO] The dogs hold the cordon for the intervention',
    ])
    expect(r.failure).toBeNull()
    expect(r.warnings.map((w) => w.id).sort()).toEqual(['aloha-cordon', 'aloha-stays'])
  })
})

describe('Continue mission: one output, the ended run’s then the continued run’s', () => {
  const APPROVED = [...UP_TO_PROMPT, 'Operator approval (approve/deny): [DEMO] Plan SR2-01 approved, waiting for every robot to reach its slot']
  const SWEEP = ['', '=== Sweep: every robot sweeps its zone ===', '[FLEET] Sent: 741 (3 WP), 665 (3 WP), 738 (3 WP) are starting']
  const FOUND = '[DETECT] Box found by robot 738 at x=1.45 y=6.51 (map), 1.6 m away, confidence 1.00, image none'
  const INSPECTED = [
    '=== Cordon: R1 and R2 cordon off zone 3 ===',
    '[DEMO] Zone 3 cordoned off',
    '=== Aloha: drive to the box, dock and open the lid ===',
    '[INSPECT] Box contents: wire 0.81; image demo/detections/contents_20261126_090000.jpg',
    '[DEMO] ALOHA done at the box',
    '=== Verdict: the operator marks the box’s contents ===',
  ]
  const read = (texts: string[]) => readMission(linesOf(texts), '', ctx, 0)
  const status = (r: ReturnType<typeof read>, id: string) => r.phases.find((p) => p.id === id)?.status

  it('continues where it ended: the phase it was in, the formation for a plan never decided, else the next phase', () => {
    expect(continueFromOf(read([...APPROVED, ...SWEEP, '[MISSION] exit 130']).phases)).toBe('sweep')
    expect(continueFromOf(read([...UP_TO_PROMPT, '[MISSION] exit 130']).phases)).toBe('formation')
    // stopped after the approval, while the dogs drove to their slots: the sweep is next
    expect(continueFromOf(read([...APPROVED, '[MISSION] exit 130']).phases)).toBe('sweep')
    expect(continueFromOf(read([...APPROVED, ...SWEEP, FOUND, ...INSPECTED, '[MISSION] exit 130']).phases)).toBe('verdict')
  })

  it('a mission that ended in its patrol, or before it, has nothing to continue', () => {
    expect(continueFromOf(read(['=== Patrol: type the operator instruction and press ENTER at any time to break the loop ===', '[MISSION] exit 130']).phases)).toBeNull()
    expect(continueFromOf(read(['No demo/waypoints/current/sweep.json: record it', '[MISSION] exit 1']).phases)).toBeNull()
  })

  it('the sweep starts over: the instruction and the approved plan stay, the box is to find again, the end is forgotten', () => {
    const r = read([...APPROVED, ...SWEEP, FOUND, '[FLEET] Not sent: no odometry yet on /ODOM_relayed_741', 'Traceback (most recent call last):', '[MISSION] exit 130', '[MISSION] continue sweep', '[DEMO] Continuing the mission from Sweep', ...SWEEP])
    expect(r.instruction?.text).toBe(ctx.defaultInstruction)
    expect(r.plans.map((p) => p.status)).toEqual(['executing'])
    expect([status(r, 'approval'), status(r, 'sweep'), status(r, 'cordon')]).toEqual(['done', 'active', 'pending'])
    expect(r).toMatchObject({ exit: null, failure: null, warnings: [], detection: null, awaiting: null })
    expect(r.timeline.map((e) => e.text)).toContain('Mission continued from the sweep')
  })

  it('the verdict is asked again on the photo already taken', () => {
    const r = readMission(
      linesOf([...APPROVED, ...SWEEP, FOUND, ...INSPECTED, '[MISSION] exit 130', '[MISSION] continue verdict', '[DEMO] Continuing the mission from Verdict', '=== Verdict: the operator marks the box’s contents ===']),
      'Operator verdict (anomaly/clear): ',
      ctx,
      0,
    )
    expect(r.awaiting).toBe('verdict')
    expect(r.detection).toMatchObject({ by: 'r3' })
    expect(r.contents).toMatchObject({ state: 'ready', objects: [{ label: 'wire', confidence: 0.81 }] })
    expect([status(r, 'inspect'), status(r, 'verdict')]).toEqual(['done', 'active'])
  })

  it('a plan left waiting is undecided, and the formation writes a new one', () => {
    const r = read([...UP_TO_PROMPT, '[MISSION] exit 130', '[MISSION] continue formation', '=== Formation: every robot to its slot in the line ===', '[DEMO] Generating a plan...'])
    expect(r.plans.map((p) => [p.n, p.status])).toEqual([
      [1, 'undecided'],
      [2, 'generating'],
    ])
    expect(status(r, 'approval')).toBe('active')
  })

  it('a continued run that could not start can be continued again from the same phase', () => {
    expect(continueFromOf(read([...APPROVED, ...SWEEP, '[MISSION] exit 130', '[MISSION] continue sweep']).phases)).toBe('sweep')
  })
})
