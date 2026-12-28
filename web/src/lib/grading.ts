// Follows the same rules as server/growwell/grading.py. Both are tested against
// shared/grading-cases.json, so change them together.
import type { Answer, Marked, Question, Quiz } from './types'

const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)$/

export function toNumber(value: unknown): number | null {
  const text = String(value ?? '').trim().replaceAll(',', '.')
  const slash = text.indexOf('/')
  if (slash >= 0) {
    const a = toNumber(text.slice(0, slash)), b = toNumber(text.slice(slash + 1))
    return a !== null && b ? a / b : null
  }
  return NUMBER.test(text) ? Number(text) : null
}
const plain = (v: unknown) => String(v ?? '').toLowerCase().trim().split(/\s+/).join(' ')

export function isCorrect(q: Pick<Question, 'type' | 'answer' | 'tolerance'>, answer: Answer | undefined): boolean {
  if (answer === null || answer === undefined) return false
  switch (q.type) {
    case 'single': return typeof answer === 'number' && answer === q.answer
    case 'multi': {
      if (!Array.isArray(answer)) return false
      const a = new Set(answer), k = new Set(q.answer as number[])
      return a.size === k.size && [...a].every((x) => k.has(x))
    }
    case 'number': {
      const a = toNumber(answer), k = toNumber(q.answer)
      return a !== null && k !== null && Math.abs(a - k) <= (q.tolerance ?? 0) + 1e-9
    }
    case 'text': return (Array.isArray(q.answer) ? q.answer : [q.answer]).some((k) => plain(k) === plain(answer))
  }
}

export function grade(quiz: Quiz, answers: Record<string, Answer>): Marked {
  const results = Object.fromEntries(quiz.questions.map((q) => [q.id, isCorrect(q, answers[q.id])]))
  const total = quiz.questions.length
  const right = Object.values(results).filter(Boolean).length
  return { right, total, score: total ? Math.round((100 * right) / total) : 0, results }
}
