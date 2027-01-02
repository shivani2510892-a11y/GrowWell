import 'fake-indexeddb/auto'
import { beforeEach, describe, expect, it } from 'vitest'
import cases from '../../shared/grading-cases.json'
import * as store from '../src/lib/db'
import { isCorrect } from '../src/lib/grading'
import { checksum, lockPin, newId, pinMatches } from '../src/lib/ids'
import { mastery, recommend } from '../src/lib/recommend'
import type { LearningRecord, Progress, Resource } from '../src/lib/types'

const res = (id: string, extra: Partial<Resource> = {}): Resource => ({
  id, kind: 'lesson', title: id, subject: 'Maths', topic: id, level: 1, description: '', version: 1, sha256: id.padEnd(64, '0'), size: 1, mime: '',
  requires: [], attachments: [], lesson_id: null, deleted: false, updated_at: 1, ...extra,
})
const quizFor = (id: string) => res(`${id}-quiz`, { kind: 'quiz', lesson_id: id })
const attempt = (quiz: string, score: number, at = 1000): LearningRecord => ({ id: newId(), type: 'attempt', resource_id: quiz, payload: { score }, created_at: at, device_id: 'd' })
const done = (id: string): [string, Progress] => [id, { resource_id: id, percent: 100, completed: true, position: 1, position_at: 1, position_device: 'd' }]

describe('grading', () => {
  it('agrees with the hub on every shared case', () => {
    for (const c of cases) expect(isCorrect(c.q as never, c.a as never), JSON.stringify(c)).toBe(c.ok)
  })
})

describe('recommendations', () => {
  const lib = [res('halves'), quizFor('halves'), res('adding', { requires: ['halves'], level: 2 }), quizFor('adding'), res('water', { subject: 'Science' })]
  const suggest = (records: LearningRecord[], progress: [string, Progress][] = [], held: string[] = lib.map((r) => r.id), now = 2000) =>
    recommend({ resources: lib, records, progress: new Map(progress), held: new Set(held), now }).map((s) => [s.resource.id, s.why])

  it('starts with lessons that need nothing first', () => expect(suggest([])).toEqual([['halves', 'next'], ['water', 'next']]))
  it('offers the quiz after a lesson', () => expect(suggest([], [done('halves')])[0]).toEqual(['halves-quiz', 'quiz']))
  it('unlocks the next lesson after a pass', () => expect(suggest([attempt('halves-quiz', 80)], [done('halves')]).map((s) => s[0])).toContain('adding'))
  it('goes back to the weak lesson', () => expect(suggest([attempt('halves-quiz', 40)], [done('halves')])[0]).toEqual(['halves', 'review']))
  it('traces a weak result to an earlier gap', () => {
    const out = suggest([attempt('halves-quiz', 40), attempt('adding-quiz', 20)], [done('halves'), done('adding')])
    expect(out.slice(0, 2)).toEqual([['halves', 'review'], ['adding', 'review']])
  })
  it('prefers what is already on the device', () => expect(suggest([], [], ['water'])[0]![0]).toBe('water'))
  it("puts a student's own classes before the rest of the library", () => {
    const out = recommend({ resources: lib, records: [], progress: new Map(), held: new Set(['halves']), now: 2000, mine: new Set(['water']) })
    expect(out.map((s) => s.resource.id)).toEqual(['water', 'halves'])
  })
  it('brings old topics back after a week', () => {
    expect(suggest([attempt('halves-quiz', 90)], [done('halves')], undefined, 8 * 86_400_000)).toContainEqual(['halves-quiz', 'refresh'])
  })
  it('weighs recent attempts most', () => {
    expect(mastery([attempt('q', 0, 1), attempt('q', 100, 2)], 'q')).toBe(65)
    expect(mastery([attempt('q', 100, 1), attempt('q', 0, 2)], 'q')).toBe(35)
  })
})

describe('device storage', () => {
  let user = ''
  beforeEach(() => { user = newId() })

  it('replaces queued progress instead of piling it up', async () => {
    await store.saveProgress(user, 'd', 'a', 20, 0.2, 1)
    await store.saveProgress(user, 'd', 'a', 10, 0.1, 2)
    const batch = await store.nextBatch(user, 10)
    expect(batch).toHaveLength(1)
    expect(batch[0]!.item.payload).toEqual({ percent: 20, position: 0.1 })
  })
  it('keeps work that changed while it was being sent', async () => {
    await store.saveProgress(user, 'd', 'a', 20, 0.2, 1)
    const sent = await store.nextBatch(user, 10)
    await store.saveProgress(user, 'd', 'a', 50, 0.5, 2)
    await store.settle(sent, [{ key: sent[0]!.key, status: 'merged' }])
    const left = await store.nextBatch(user, 10)
    expect(left).toHaveLength(1)
    await store.settle(left, [{ key: left[0]!.key, status: 'merged' }])
    expect(await store.nextBatch(user, 10)).toHaveLength(0)
  })
  it('stops resending rejected work but does not delete it', async () => {
    const r = attempt('q', 50)
    await store.saveRecord(user, r)
    const sent = await store.nextBatch(user, 10)
    await store.settle(sent, [{ key: r.id, status: 'rejected', reason: 'x' }])
    expect(await store.nextBatch(user, 10)).toHaveLength(0)
    expect((await (await store.db()).get('outbox', r.id))!.state).toBe('rejected')
  })
  it('queues all history again for a replacement hub', async () => {
    await (await store.db()).put('sessions', { id: user, name: 'A', token: 't', hubId: 'old', pin: { salt: '', hash: '' }, needsSignIn: false })
    const r = attempt('q', 50)
    await store.saveRecord(user, r)
    await store.settle(await store.nextBatch(user, 10), [{ key: r.id, status: 'accepted' }])
    await store.hubReplaced('new')
    expect((await store.nextBatch(user, 10)).map((o) => o.key)).toEqual([r.id])
  })
  it('joins a file from pieces and tracks where to resume', async () => {
    const data = crypto.getRandomValues(new Uint8Array(1000)), sha = await checksum(data)
    await store.addPart(sha, 0, data.subarray(0, 300))
    expect(await store.partsLength(sha)).toBe(300)
    await store.addPart(sha, 300, data.subarray(300))
    expect(await checksum(await store.joinParts(sha))).toBe(sha)
  })
  it('deletes a file only when nothing else uses it', async () => {
    const sha = newId() + newId()
    await store.putBlob(sha, new Uint8Array(4))
    await store.hold(res('one', { sha256: sha }))
    await store.hold(res('two', { sha256: sha }))
    await store.letGo(['one'])
    expect(await store.getBlob(sha)).toBeDefined()
    await store.letGo(['two'])
    expect(await store.getBlob(sha)).toBeUndefined()
  })
  it('checks a PIN without a hub', () => {
    const lock = lockPin('1234')
    expect(pinMatches('1234', lock)).toBe(true)
    expect(pinMatches('1235', lock)).toBe(false)
  })
})
