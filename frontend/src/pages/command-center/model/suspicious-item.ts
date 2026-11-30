import type { MissionSnapshot } from '@/shared/api'
import { robotOf, type RobotKey } from '@/shared/config'
import { formatPercent, formatTimeOfDay, type Tone } from '@/shared/lib'
import type { DetectionBox } from '@/shared/ui/DetectionImage'
import type { IconName } from '@/shared/ui/Icon'

export interface FindingView {
  /** The robot that found it, and stays locked on to it */
  by: RobotKey
  /** The finding robot's photo of the box, when its report has one; empty when found by reaching it (demo/find_box.py) */
  snapshot: string
  /** Found where demo/assets/box.json has it, by a robot that reached it (demo/find_box.py reports confidence 1.00), not
   * estimated from a camera: no confidence, no refinements */
  atKnownPlace: boolean
  detection: DetectionBox | null
  x: number
  y: number
  dist: number
  confidence: number
  /** Clock times; the first sighting stays the Found time */
  foundAt: string
  refinedAt: string | null
  refinements: number
}

export interface ContentsView {
  state: 'waiting' | 'capturing' | 'ready'
  src: string | null
  objects: Array<{ label: string; confidence: number; box: DetectionBox }>
  /** Seconds left of the 5 s hold */
  holdLeft: number | null
  takenAt: string | null
}

/** An image as the lightbox enlarges it */
export interface ImageView {
  src: string
  boxes: DetectionBox[]
  aspect: string
  caption: string
  meta: string
}

export interface SuspiciousItemView {
  /** What the panel shows: what it waits for (every dog searching), then the box the robot that found it locked on to,
   * with its photo, then the ALOHA's photo of the contents */
  stage: 'waiting' | 'finding' | 'contents'
  status: { tone: Tone; icon: IconName; text: string }
  finding: FindingView | null
  contents: ContentsView | null
  images: { finding: ImageView | null; contents: ImageView | null }
}

/** The alarm: the ALOHA's photos show something in the box, and the operator has not given the verdict yet. The
 * screen's outline blinks red meanwhile, to call for a decision on an intervention; the verdict, either way, ends it */
export function anomalyAlarmOf(snap: MissionSnapshot): boolean {
  const { run, contents, verdict } = snap
  return run.status === 'running' && contents.state === 'ready' && contents.objects.length > 0 && verdict === null
}

/** The contents photo, while the Operator panel does not show it for the verdict */
export function contentsOf(snap: MissionSnapshot): ContentsView | null {
  const { contents } = snap
  const { holdEndsAt } = snap.robots.aloha.arms
  if (contents.state === 'failed') return null
  return {
    state: contents.state === 'ready' ? 'ready' : contents.state,
    src: contents.photo?.url ?? null,
    objects: contents.objects.map((o) => ({ label: o.label, confidence: o.confidence, box: o.box ?? { x: 0, y: 0, w: 0, h: 0 } })),
    holdLeft: holdEndsAt === null ? null : Math.max(0, Math.ceil((holdEndsAt - snap.serverTime) / 1000)),
    takenAt: contents.photo ? formatTimeOfDay(contents.photo.at) : null,
  }
}

export function contentsImageOf(snap: MissionSnapshot): ImageView | null {
  const { photo, objects } = snap.contents
  if (!photo) return null
  return {
    src: photo.url,
    boxes: objects.flatMap((o) => (o.box ? [{ ...o.box, label: o.label, confidence: o.confidence }] : [])),
    // the two wrist cameras side by side: the image's own shape
    aspect: 'auto',
    caption: `ALOHA · wrist cameras · ${formatTimeOfDay(photo.at)}`,
    meta: [objects.map((o) => `${o.label} ${formatPercent(o.confidence)}`).join(', '), photo.path].filter(Boolean).join(' · '),
  }
}

function findingOf(snap: MissionSnapshot): FindingView | null {
  const { detection } = snap
  return detection && {
    by: detection.by,
    snapshot: detection.snapshot.url,
    atKnownPlace: detection.confidence >= 1 && detection.refinements === 0,
    detection: detection.snapshot.box ? { ...detection.snapshot.box, label: 'box', confidence: detection.confidence } : null,
    x: detection.x,
    y: detection.y,
    dist: detection.distM,
    confidence: detection.confidence,
    foundAt: formatTimeOfDay(detection.foundAt),
    refinedAt: detection.refinedAt === null ? null : formatTimeOfDay(detection.refinedAt),
    refinements: detection.refinements,
  }
}

/** The finding's photo, enlarged: the box as the report shows it, at the image's own shape. Null without a photo */
export function findingImageOf(snap: MissionSnapshot): ImageView | null {
  const { detection } = snap
  const finding = findingOf(snap)
  if (!detection || !finding?.snapshot) return null
  return {
    src: finding.snapshot,
    boxes: finding.detection ? [finding.detection] : [],
    aspect: 'auto',
    caption: `${detection.by.toUpperCase()} · ${finding.atKnownPlace ? 'ANOMALOUS OBJECT' : 'BOX FOUND'} · ${finding.refinedAt ?? finding.foundAt}`,
    meta: [finding.atKnownPlace ? null : `box ${formatPercent(detection.confidence)}`, detection.snapshot.path].filter(Boolean).join(' · '),
  }
}

/** `contentsInOperator`: the Operator panel shows the photo for the verdict, so this panel shows the finding instead */
export function suspiciousItemOf(snap: MissionSnapshot, contentsInOperator: boolean): SuspiciousItemView {
  const finding = findingOf(snap)
  const contents = contentsOf(snap)
  const stage = contents && contents.state !== 'waiting' && !contentsInOperator ? 'contents' : finding ? 'finding' : 'waiting'
  // Until it is found, no robot is singled out: every dog searches its zone
  const searching = snap.phases.some((p) => p.id === 'sweep' && p.status === 'active')
  const status: SuspiciousItemView['status'] =
    stage === 'contents'
      ? { tone: 'live', icon: 'camera', text: 'ALOHA photo' }
      : finding
        ? { tone: 'warn', icon: 'warn', text: `${robotOf(finding.by).label} found it · locked on` }
        : searching
          ? { tone: 'live', icon: 'wait', text: 'R1–R3 searching' }
          : { tone: 'neutral', icon: 'wait', text: 'Not found yet' }
  return {
    stage,
    status,
    finding,
    contents,
    images: { finding: findingImageOf(snap), contents: contentsImageOf(snap) },
  }
}
