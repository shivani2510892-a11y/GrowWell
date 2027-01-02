// Suggests what to study next. It uses only what is already on the device, so it works offline.
import type { LearningRecord, Progress, Resource } from './types'

export const PASS = 60
const DAY = 86_400_000

export interface Suggestion { resource: Resource; reason: string; why: 'continue' | 'review' | 'quiz' | 'next' | 'refresh'; weight: number }
interface Input {
  resources: Resource[]; progress: Map<string, Progress>; records: LearningRecord[]
  /** Ids on this device. */ held: Set<string>
  now: number
  /** What the student's classes cover. Empty if they aren't in a class. */ mine?: Set<string> | null
}

/** 0–100 for one quiz. Recent attempts count most, so one bad day fades once a student improves. */
export function mastery(records: LearningRecord[], quizId: string): number | null {
  const scores = records.filter((r) => r.type === 'attempt' && r.resource_id === quizId)
    .sort((a, b) => a.created_at - b.created_at).map((r) => r.payload.score ?? 0)
  return scores.length ? scores.reduce((m, s) => 0.35 * m + 0.65 * s) : null
}

export function recommend({ resources, progress, records, held, now, mine }: Input): Suggestion[] {
  const live = resources.filter((r) => !r.deleted)
  const byId = new Map(live.map((r) => [r.id, r]))
  const quizOf = new Map(live.filter((r) => r.kind === 'quiz' && r.lesson_id).map((r) => [r.lesson_id!, r]))
  const level = (lesson: Resource) => { const q = quizOf.get(lesson.id); return q ? mastery(records, q.id) : null }
  const finished = (id: string) => progress.get(id)?.completed ?? false
  const out = new Map<string, Suggestion>()
  const add = (resource: Resource, why: Suggestion['why'], weight: number, reason: string) => {
    // A lesson that can be opened right now beats a slightly better one that can't.
    // Anything for the student's own classes comes before the rest of the library.
    const s = { resource, why, reason, weight: weight + (held.has(resource.id) ? 15 : 0) + (mine?.has(resource.id) ? 1000 : 0) }
    if ((out.get(resource.id)?.weight ?? -1) < s.weight) out.set(resource.id, s)
  }

  for (const lesson of live.filter((r) => r.kind === 'lesson')) {
    const m = level(lesson), quiz = quizOf.get(lesson.id), p = progress.get(lesson.id)
    if (m !== null && m < PASS) {
      // A weak result often starts one step earlier. Send the student there first.
      const weakBase = lesson.requires.map((id) => byId.get(id)).find((r) => {
        const b = r && level(r)
        return r && (b === null ? !finished(r.id) : b! < PASS)
      })
      if (weakBase) add(weakBase, 'review', 95, `“${lesson.title}” builds on this, so start here`)
      add(lesson, 'review', 80 + (PASS - m) / 10, `Your quiz score on ${lesson.topic.toLowerCase()} is ${Math.round(m)}%. Read it again, then retry`)
      continue
    }
    if (!finished(lesson.id)) {
      if (p && p.percent > 0) { add(lesson, 'continue', 75, `You're ${p.percent}% of the way through`); continue }
      const ready = lesson.requires.every((id) => {
        const r = byId.get(id)
        return !r || (finished(id) && (level(r) ?? 100) >= PASS)
      })
      if (ready) add(lesson, 'next', 50 - lesson.level * 2, lesson.requires.length ? "You've finished what comes before it" : `A good place to start ${lesson.subject.toLowerCase()}`)
      continue
    }
    if (quiz && m === null) { add(quiz, 'quiz', 70, `You finished “${lesson.title}”. See what you remember`); continue }
    if (quiz && m !== null) {
      const last = Math.max(...records.filter((r) => r.resource_id === quiz.id).map((r) => r.created_at))
      const days = Math.floor((now - last) / DAY)
      if (days >= 7) add(quiz, 'refresh', 30 + Math.min(days, 30) / 3, `It's been ${days} days since you tried this`)
    }
  }
  return [...out.values()].sort((a, b) => b.weight - a.weight || a.resource.title.localeCompare(b.resource.title))
}
