export type Citation = Record<string, unknown>
export type DemoSession = { session_id: string; employee_id: string; demo: boolean; warning: string }
export type ChatResponse = {
  session_id: string; employee_id: string; answer: string; citations: Citation[]
  status: string; refusal: string | null; pending_ticket: Record<string, unknown> | null
  awaiting_confirmation: boolean; error: { code?: string; message?: string } | null; intent: string | null
}
export type VoiceResponse = ChatResponse & {
  transcript: string; audio_url?: string | null; audio_id?: string | null
  tts_error?: { code?: string; message?: string } | null
}
export type VoiceStatus = {
  enabled: boolean; stt: { available: boolean; max_bytes?: number; max_seconds?: number; model?: string }
  tts: { available: boolean; provider?: string }
}
export type Readiness = { ready: boolean; checks: Record<string, boolean> }

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  try { response = await fetch(path, { ...init, cache: 'no-store' }) }
  catch { throw new ApiError('Cannot reach the helpdesk service. Check that the backend is running.', 0) }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string | { message?: string } } | null
    const detail = body?.detail
    const message = typeof detail === 'string' ? detail : detail?.message
    throw new ApiError(message || `The service returned HTTP ${response.status}.`, response.status)
  }
  return response.json() as Promise<T>
}

export const api = {
  health: (signal?: AbortSignal) => request<{ status: string }>('/api/health', { signal }),
  ready: (signal?: AbortSignal) => request<Readiness>('/api/ready', { signal }),
  voiceStatus: (signal?: AbortSignal) => request<VoiceStatus>('/api/voice/status', { signal }),
  createSession: (signal?: AbortSignal) => request<DemoSession>('/api/demo/session', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', signal,
  }),
  checkSession: (id: string, signal?: AbortSignal) => request<DemoSession>(`/api/demo/session/${encodeURIComponent(id)}`, { signal }),
  chat: (sessionId: string, message: string, confirmed = false, signal?: AbortSignal) => request<ChatResponse>('/api/chat', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, message, confirmed }), signal,
  }),
  voiceChat: (sessionId: string, file: File, signal?: AbortSignal) => {
    const body = new FormData()
    body.set('file', file)
    body.set('session_id', sessionId)
    body.set('speak_reply', 'true')
    return request<VoiceResponse>('/api/voice/chat', { method: 'POST', body, signal })
  },
  audio: async (path: string, sessionId: string, signal?: AbortSignal) => {
    const url = new URL(path, window.location.origin)
    if (url.origin !== window.location.origin || !/^\/api\/voice\/audio\/[a-f0-9-]+$/.test(url.pathname) || url.searchParams.get('session_id') !== sessionId) {
      throw new ApiError('The reply audio URL is invalid for this session.', 0)
    }
    const response = await fetch(url.pathname + url.search, { cache: 'no-store', signal })
    if (!response.ok) throw new ApiError('Reply audio has expired or is unavailable.', response.status)
    return response.blob()
  },
}

export function validateAudio(file: File, maxBytes = 5_000_000): string | null {
  const extension = file.name.split('.').pop()?.toLowerCase()
  if (!extension || !['wav', 'webm', 'ogg', 'mp3', 'flac', 'm4a'].includes(extension)) return 'Choose a WAV, WebM, OGG, MP3, FLAC, or M4A audio file.'
  if (!file.size) return 'The audio file is empty.'
  if (file.size > maxBytes) return `Audio must be under ${(maxBytes / 1_000_000).toFixed(1)} MB.`
  return null
}
