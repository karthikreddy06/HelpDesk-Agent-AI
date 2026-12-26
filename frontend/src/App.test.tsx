import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from './App'
import { validateAudio } from './api'

const session = { conversation_id: 'session-1', employee_id: 'E102', title: 'New conversation' }
const baseAnswer = { session_id: 'session-1', employee_id: 'E102', answer: '24 days of annual leave.', citations: [], status: 'completed', refusal: null, pending_ticket: null, awaiting_confirmation: false, error: null, intent: 'policy' }
let chatAnswers: Record<string, unknown>[]
let requests: { path: string; init?: RequestInit }[]
let chatError = false
let authenticated = true

function response(body: unknown, status = 200) { return { ok: status < 400, status, json: async () => body, blob: async () => new Blob(['RIFF'], { type: 'audio/wav' }) } as Response }
beforeEach(() => {
  chatAnswers = []
  requests = []
  chatError = false
  authenticated = true
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    requests.push({ path: String(path), init })
    if (String(path) === '/api/health') return response({ status: 'ok' })
    if (String(path) === '/api/ready') return response({ ready: true, checks: { qdrant: true, mcp: true } })
    if (String(path) === '/api/voice/status') return response({ enabled: true, stt: { available: true, max_bytes: 5_000_000, max_seconds: 60 }, tts: { available: true } })
    if (String(path) === '/api/auth/me') return authenticated ? response({ employee: { employee_id: 'E102', full_name: 'Arjun Mehta', email: 'arjun@northwind.example', role: 'employee', department: 'Engineering' }, csrf_token: 'test-csrf' }) : response({ detail: 'Authentication required' }, 401)
    if (String(path) === '/api/auth/login') { authenticated = true; return response({ employee: { employee_id: 'E102', full_name: 'Arjun Mehta', email: 'arjun@northwind.example', role: 'employee', department: 'Engineering' }, csrf_token: 'test-csrf' }) }
    if (String(path) === '/api/auth/logout') { authenticated = false; return response({ ok: true }) }
    if (String(path) === '/api/conversations' && init?.method === 'POST') return response(session)
    if (String(path) === '/api/conversations') return response([])
    if (String(path) === '/api/demo/session') return response(session)
    if (String(path).startsWith('/api/demo/session/')) return response(session)
    if (String(path) === '/api/chat') return chatError ? response({ detail: 'Service unavailable' }, 503) : response(chatAnswers.shift() ?? baseAnswer)
    if (String(path) === '/api/voice/chat') return response({ ...baseAnswer, transcript: 'How much leave?', audio_url: '/api/voice/audio/1234?session_id=session-1' })
    if (String(path).startsWith('/api/voice/audio/')) return response(null)
    return response({ detail: 'Missing route' }, 404)
  }))
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:reply'), revokeObjectURL: vi.fn() }))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks() })

async function ready() { render(<App />); await screen.findByText('E102 · Engineering'); await screen.findByText('Services ready'); await waitFor(() => expect(requests.some(x => x.path === '/api/conversations' && x.init?.method === 'POST')).toBe(true)) }

describe('helpdesk frontend', () => {
  it('protects the workspace and signs in an employee', async () => {
    authenticated = false
    render(<App />)
    await screen.findByRole('button', { name: 'Sign in' })
    expect(screen.queryByText('AI Helpdesk')).not.toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Employee ID or work email'), 'E102')
    await userEvent.type(screen.getByLabelText('Password'), 'TestPassword!')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('E102 · Engineering')).toBeInTheDocument()
  })
  it('logs out and hides employee data', async () => {
    await ready()
    await userEvent.click(screen.getByRole('button', { name: 'Logout' }))
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByText('E102 · Engineering')).not.toBeInTheDocument()
  })
  it('restores employee session and reports actual service status', async () => {
    await ready()
    expect(screen.getByText('Services ready')).toBeInTheDocument()
    expect(screen.getByText('Voice ready')).toBeInTheDocument()
    expect(screen.getByText('E102 · Engineering')).toBeInTheDocument()
    expect(requests.some(x => x.path === '/api/conversations' && !x.init?.method)).toBe(true)
  })
  it('sends text in the current session without an employee override and renders citations', async () => {
    chatAnswers.push({ ...baseAnswer, citations: [{ document_id: 'POL-HR-001', section_title: 'Annual leave', citation_id: 'POL-HR-001#annual#0', excerpt: '24 days' }] })
    await ready()
    await userEvent.click(screen.getByRole('button', { name: /Annual leave/i }))
    expect(await screen.findByText('24 days of annual leave.')).toBeInTheDocument()
    await userEvent.click(screen.getByText('Sources'))
    expect(screen.getByText('POL-HR-001')).toBeInTheDocument()
    expect(screen.getByText('24 days')).toBeInTheDocument()
    const body = JSON.parse(String(requests.find(x => x.path === '/api/chat')?.init?.body))
    expect(body).toEqual({ session_id: 'session-1', message: 'What is the annual leave policy at Northwind Labs?', confirmed: false })
  })
  it('renders agent markdown as text rather than unsafe HTML', async () => {
    chatAnswers.push({ ...baseAnswer, answer: '<img src=x onerror=alert(1)> **Safe**' })
    await ready()
    await userEvent.click(screen.getByRole('button', { name: /Annual leave/i }))
    expect(await screen.findByText(/<img src=x onerror=alert/)).toBeInTheDocument()
    expect(document.querySelector('.message-body img')).toBeNull()
  })
  it('shows the server ticket preview and confirms through chat only', async () => {
    chatAnswers.push({ ...baseAnswer, answer: 'Please confirm.', pending_ticket: { category: 'IT', description: 'Wi-Fi issue', idempotency_key: 'hidden' }, awaiting_confirmation: true, status: 'clarification' }, { ...baseAnswer, answer: 'Ticket TK-123 created.', intent: 'ticket_create' })
    await ready()
    await userEvent.click(screen.getByRole('button', { name: /Create a ticket/i }))
    const preview = await screen.findByRole('region', { name: 'Ticket preview' })
    expect(within(preview).getByText('Wi-Fi issue')).toBeInTheDocument()
    expect(within(preview).queryByText('hidden')).not.toBeInTheDocument()
    await userEvent.click(within(preview).getByRole('button', { name: 'Confirm ticket' }))
    expect(await screen.findByText('Ticket TK-123 created.')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Ticket preview' })).not.toBeInTheDocument()
    const calls = requests.filter(x => x.path === '/api/chat')
    expect(JSON.parse(String(calls[1].init?.body))).toEqual({ session_id: 'session-1', message: 'yes', confirmed: true })
    expect(requests.some(x => x.path === '/api/tickets')).toBe(false)
  })
  it('resets the conversation and starts a fresh session', async () => {
    await ready()
    await userEvent.click(screen.getByRole('button', { name: /Annual leave/i }))
    await screen.findByText('24 days of annual leave.')
    await userEvent.click(screen.getByRole('button', { name: 'New conversation' }))
    await waitFor(() => expect(screen.queryByText('24 days of annual leave.')).not.toBeInTheDocument())
    expect(requests.filter(x => x.path === '/api/conversations' && x.init?.method === 'POST')).toHaveLength(2)
  })
  it('validates audio uploads before sending', async () => {
    await ready()
    const fileInput = screen.getByLabelText('Choose audio file')
    fireEvent.change(fileInput, { target: { files: [new File(['text'], 'bad.txt', { type: 'text/plain' })] } })
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a WAV')
    expect(requests.some(x => x.path === '/api/voice/chat')).toBe(false)
    expect(validateAudio(new File([], 'empty.wav'))).toMatch(/empty/)
    expect(validateAudio(new File([new Uint8Array(6)], 'large.wav'), 5)).toMatch(/under/)
  })
  it('uploads voice, displays Whisper transcript, and obtains session-scoped reply audio', async () => {
    await ready()
    fireEvent.change(screen.getByLabelText('Choose audio file'), { target: { files: [new File(['RIFF'], 'question.wav', { type: 'audio/wav' })] } })
    expect(await screen.findByText('How much leave?')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText('Spoken assistant reply')).toBeInTheDocument())
    const form = requests.find(x => x.path === '/api/voice/chat')?.init?.body as FormData
    expect(form.get('session_id')).toBe('session-1')
    expect(form.get('employee_id')).toBeNull()
    expect(requests.some(x => x.path === '/api/voice/audio/1234?session_id=session-1')).toBe(true)
  })
  it('handles microphone permission failure and keeps upload available', async () => {
    vi.stubGlobal('MediaRecorder', Object.assign(vi.fn(), { isTypeSupported: () => true }))
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn().mockRejectedValue(new Error('denied')) } })
    await ready()
    await userEvent.click(screen.getByRole('button', { name: 'Start recording' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Microphone permission was denied')
    expect(screen.getByRole('button', { name: 'Upload audio' })).toBeEnabled()
  })
  it('stops an explicit recording, releases the track, and submits the audio', async () => {
    const stopTrack = vi.fn()
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: stopTrack }] }) } })
    class Recorder {
      static isTypeSupported() { return true }
      state = 'recording'
      ondataavailable: ((event: { data: Blob }) => void) | null = null
      onstop: (() => void) | null = null
      onerror: (() => void) | null = null
      start() {}
      stop() { this.state = 'inactive'; this.ondataavailable?.({ data: new Blob(['RIFF'], { type: 'audio/webm' }) }); this.onstop?.() }
    }
    vi.stubGlobal('MediaRecorder', Recorder)
    await ready()
    await userEvent.click(screen.getByRole('button', { name: 'Start recording' }))
    expect(await screen.findByText(/Recording 0:00/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Stop recording' }))
    await waitFor(() => expect(requests.some(x => x.path === '/api/voice/chat')).toBe(true))
    expect(stopTrack).toHaveBeenCalled()
  })
  it('surfaces chat errors and offers recovery', async () => {
    await ready()
    chatError = true
    await userEvent.click(screen.getByRole('button', { name: /Annual leave/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Service unavailable')
    expect(screen.getByRole('button', { name: /Retry/i })).toBeInTheDocument()
    chatError = false
    await userEvent.click(screen.getByRole('button', { name: /Retry/i }))
    expect(await screen.findByText('24 days of annual leave.')).toBeInTheDocument()
  })
})
