export type Kind = 'lesson' | 'quiz' | 'pdf' | 'image'

export interface Resource {
  id: string; kind: Kind; title: string; subject: string; topic: string; level: number; description: string
  version: number; sha256: string; size: number; mime: string
  requires: string[]; attachments: string[]; lesson_id: string | null; deleted: boolean; updated_at: number
}
export type Answer = number | number[] | string | null
export interface Question {
  id: string; type: 'single' | 'multi' | 'number' | 'text'; prompt: string; explain: string
  options?: string[]; answer: number | number[] | string | string[]; tolerance?: number
}
export interface Quiz { questions: Question[] }
export interface Marked { right: number; total: number; score: number; results: Record<string, boolean> }
export interface AttemptPayload extends Marked { quiz_sha: string; answers: Record<string, Answer>; seconds?: number }

export interface LearningRecord {
  id: string; type: 'attempt' | 'completion'; resource_id: string; payload: Partial<AttemptPayload>; created_at: number; device_id: string
}
export interface Progress {
  resource_id: string; percent: number; completed: boolean; position: number; position_at: number; position_device: string
}
export interface Session {
  id: string; name: string; token: string; hubId: string
  /** Salted hash, so a shared phone can switch students with no hub nearby. */
  pin: { salt: string; hash: string }
  needsSignIn: boolean
}
/** A piece of work waiting to reach the hub. `rev` changes each time it is edited. */
export interface OutboxItem {
  key: string; userId: string; rev: string; queuedAt: number; state: 'queued' | 'rejected'; reason?: string
  item: { type: string; id?: string; resource_id: string; created_at: number; payload: Record<string, unknown> }
}
export interface PushResult {
  key: string; status: 'accepted' | 'duplicate' | 'merged' | 'rejected'; reason?: string; record?: LearningRecord; progress?: Progress
}
/** A class this student is in. `resource_ids` is every lesson, quiz and file it covers. */
export interface ClassInfo { id: string; name: string; subject: string; teacher: string; resource_ids: string[] }
export interface Held { id: string; sha: string; version: number; at: number }
