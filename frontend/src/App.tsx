import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent, KeyboardEvent } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ArrowRight, AudioLines, Check, CircleHelp, FileAudio, Headphones, Menu, Mic, Pause, Plus, RotateCcw, Send, ShieldCheck, Square, Upload, X } from 'lucide-react'
import { api, ApiError, validateAudio } from './api'
import type { ChatResponse, Citation, DemoSession, Readiness, VoiceStatus, Employee, Conversation, Ticket } from './api'

type Message = {
  id: number; role: 'user' | 'assistant'; text: string; channel: 'text' | 'voice'
  citations?: Citation[]; pending?: Record<string, unknown> | null; awaiting?: boolean
  status?: string; audioUrl?: string | null; ttsError?: string | null
}
const suggestions = [
  { category: 'HR POLICY', title: 'Annual leave', prompt: 'What is the annual leave policy at Northwind Labs?' },
  { category: 'MY RECORDS', title: 'Leave balance', prompt: 'How many leave days does E102 have left?' },
  { category: 'IT SUPPORT', title: 'Assigned assets', prompt: 'Which IT assets are assigned to E102?' },
  { category: 'NEW REQUEST', title: 'Create a ticket', prompt: 'Create a ticket, my laptop will not boot.' },
]
const nowId = (() => { let current = 0; return () => ++current })()
const allowedMicTypes = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']

function field(value: unknown): string {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}
function citationLabel(c: Citation): string {
  return field(c.section_title) || field(c.document_id) || field(c.citation_id) || 'Policy source'
}
function CitationList({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null
  return <details className="sources"><summary>Sources <span>{citations.length}</span></summary>
    <ul>{citations.map((citation, index) => <li key={`${field(citation.citation_id)}-${index}`}>
      <strong>{citationLabel(citation)}</strong>
      {!!(citation.section_title && citation.document_id) && <small>{field(citation.document_id)}</small>}
      {!!citation.citation_id && <code>{field(citation.citation_id)}</code>}
      {!!(citation.excerpt || citation.text) && <p>{field(citation.excerpt || citation.text)}</p>}
    </li>)}</ul>
  </details>
}
function TicketPreview({ data, onConfirm, onCancel, disabled }: { data: Record<string, unknown>; onConfirm: () => void; onCancel: () => void; disabled: boolean }) {
  const rows = Object.entries(data).filter(([key, value]) => !/key|token|secret/i.test(key) && (typeof value === 'string' || typeof value === 'number'))
  return <section className="ticket-preview" aria-label="Ticket preview">
    <div className="ticket-heading"><span className="ticket-icon"><CircleHelp size={17} /></span><strong>Review ticket request</strong></div>
    <dl>{rows.map(([key, value]) => <div key={key}><dt>{key.replaceAll('_', ' ')}</dt><dd>{String(value)}</dd></div>)}</dl>
    <p>Nothing is submitted until you confirm.</p>
    <div className="ticket-actions"><button type="button" className="primary small" onClick={onConfirm} disabled={disabled}><Check size={16} /> Confirm ticket</button><button type="button" className="ghost small" onClick={onCancel} disabled={disabled}>Cancel</button></div>
  </section>
}

export default function App() {
  const [employee, setEmployee] = useState<Employee | null>(null)
  const [checking, setChecking] = useState(true)
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  useEffect(() => { void api.me().then(setEmployee).catch(() => {}).finally(() => setChecking(false)) }, [])
  useEffect(() => { const expired = () => { setEmployee(null); setPassword(''); setError('Your session expired. Sign in again.') }; window.addEventListener('helpdesk-session-expired', expired); return () => window.removeEventListener('helpdesk-session-expired', expired) }, [])
  const login = async (event: FormEvent) => {
    event.preventDefault(); setError(''); setLoading(true)
    try { setEmployee(await api.login(identifier, password)); setPassword('') }
    catch (cause) { setError(errorText(cause)) }
    finally { setLoading(false) }
  }
  const logout = async () => { try { await api.logout() } finally { setEmployee(null); setPassword('') } }
  if (checking) return <main className="login-page"><p role="status">Restoring your session…</p></main>
  if (!employee) return <main className="login-page"><form className="login-card" onSubmit={event => void login(event)}>
    <div className="login-brand">N<span>.</span> <strong>northwind labs</strong></div>
    <small>EMPLOYEE EXPERIENCE</small><h1>Welcome back</h1><p>Sign in to your HR and IT helpdesk.</p>
    <label htmlFor="identifier">Employee ID or work email</label><input id="identifier" autoComplete="username" required value={identifier} onChange={event => setIdentifier(event.target.value)} />
    <label htmlFor="password">Password</label><div className="password-field"><input id="password" type={showPassword ? 'text' : 'password'} autoComplete="current-password" required value={password} onChange={event => setPassword(event.target.value)} /><button type="button" onClick={() => setShowPassword(value => !value)}>{showPassword ? 'Hide' : 'Show'}</button></div>
    {error && <p role="alert" className="login-error">{error}</p>}<button className="primary login-submit" disabled={loading}>{loading ? 'Signing in…' : 'Sign in'}</button>
    <p className="demo-hint">Local evaluation accounts are documented in the README.</p>
  </form></main>
  return <Workspace employee={employee} onLogout={() => void logout()} />
}

function Workspace({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  const [session, setSession] = useState<DemoSession | null>(null)
  const [history, setHistory] = useState<Conversation[]>([])
  const [tickets, setTickets] = useState<Ticket[]>([])
  const [view, setView] = useState<'chat' | 'tickets' | 'profile'>('chat')
  const [messages, setMessages] = useState<Message[]>([])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [recording, setRecording] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState('')
  const [retryText, setRetryText] = useState<{ text: string; confirmed: boolean } | null>(null)
  const [health, setHealth] = useState(false)
  const [readiness, setReadiness] = useState<Readiness | null>(null)
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatus | null>(null)
  const [audioUrls, setAudioUrls] = useState<Record<number, string>>({})
  const [playingId, setPlayingId] = useState<number | null>(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [sessionLoading, setSessionLoading] = useState(true)
  const abortRef = useRef<AbortController | null>(null)
  const sessionAbortRef = useRef<AbortController | null>(null)
  const generationRef = useRef(0)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const recordingStartRef = useRef(0)
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const fileRef = useRef<HTMLInputElement | null>(null)
  const audioRefs = useRef<Record<number, HTMLAudioElement | null>>({})
  const messageEndRef = useRef<HTMLDivElement | null>(null)
  const urlsRef = useRef<string[]>([])

  const refreshStatus = useCallback(async () => {
    const results = await Promise.allSettled([api.health(), api.ready(), api.voiceStatus()])
    setHealth(results[0].status === 'fulfilled' && results[0].value.status === 'ok')
    setReadiness(results[1].status === 'fulfilled' ? results[1].value : { ready: false, checks: {} })
    setVoiceStatus(results[2].status === 'fulfilled' ? results[2].value : null)
  }, [])

  const clearAudio = useCallback(() => {
    Object.values(audioRefs.current).forEach(element => element?.pause())
    audioRefs.current = {}
    setPlayingId(null)
    urlsRef.current.forEach(url => URL.revokeObjectURL(url))
    urlsRef.current = []
    setAudioUrls({})
  }, [])

  const stopRecording = useCallback(() => {
    if (timerRef.current) clearInterval(timerRef.current)
    timerRef.current = null
    if (recorderRef.current?.state === 'recording') recorderRef.current.stop()
    streamRef.current?.getTracks().forEach(track => track.stop())
    streamRef.current = null
    setRecording(false)
  }, [])

  const newSession = useCallback(async () => {
    generationRef.current += 1
    const generation = generationRef.current
    abortRef.current?.abort()
    sessionAbortRef.current?.abort()
    stopRecording()
    clearAudio()
    setSession(null); setMessages([]); setDraft(''); setError(''); setRetryText(null); setBusy(false); setConfirming(false); setSessionLoading(true)
    const controller = new AbortController()
    sessionAbortRef.current = controller
    try {
      const result = await api.createSession(controller.signal)
      if (generation === generationRef.current) { setSession(result); setView('chat'); void api.conversations().then(setHistory).catch(() => {}) }
    } catch (cause) {
      if (generation === generationRef.current && !(cause instanceof DOMException && cause.name === 'AbortError')) setError(errorText(cause))
    } finally { if (generation === generationRef.current) setSessionLoading(false) }
  }, [clearAudio, stopRecording])

  const openConversation = useCallback(async (id: string) => {
    generationRef.current += 1
    abortRef.current?.abort(); stopRecording(); clearAudio(); setError(''); setBusy(false)
    try {
      const saved = await api.conversation(id)
      setSession({ session_id: saved.conversation_id, employee_id: employee.employee_id, demo: false, warning: '' })
      const items: Message[] = saved.messages.map(item => ({ id: nowId(), role: item.role, channel: item.channel, text: item.content, citations: item.citations, status: item.status }))
      const last = items.at(-1)
      if (last?.role === 'assistant' && saved.pending_ticket) { last.pending = saved.pending_ticket; last.awaiting = true }
      setMessages(items); setView('chat'); setSidebarOpen(false)
      setSessionLoading(false)
    } catch (cause) { setError(errorText(cause)) }
  }, [clearAudio, employee.employee_id, stopRecording])

  useEffect(() => {
    void api.conversations().then(items => { setHistory(items); if (items.length) void openConversation(items[0].conversation_id); else void newSession() }).catch(() => void newSession())
    void refreshStatus()
    const interval = window.setInterval(() => { void refreshStatus() }, 45_000)
    return () => { generationRef.current++; abortRef.current?.abort(); sessionAbortRef.current?.abort(); stopRecording(); urlsRef.current.forEach(url => URL.revokeObjectURL(url)); window.clearInterval(interval) }
  }, [newSession, openConversation, refreshStatus, stopRecording])
  useEffect(() => { messageEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [messages, busy])

  const receive = useCallback(async (response: ChatResponse, channel: 'text' | 'voice', transcript?: string, sourceId?: number, generation?: number) => {
    if (generation !== generationRef.current) return
    if (response.session_id !== session?.session_id || response.employee_id !== session.employee_id) throw new Error('The service returned a different conversation. Start a new conversation.')
    const voice = channel === 'voice' ? response as typeof response & { audio_url?: string | null; tts_error?: { message?: string } | null } : null
    const assistantId = nowId()
    if (transcript) setMessages(items => items.map(item => item.id === sourceId ? { ...item, text: transcript } : item))
    setMessages(items => [...items, { id: assistantId, role: 'assistant', channel, text: response.answer, citations: response.citations || [], pending: response.pending_ticket, awaiting: response.awaiting_confirmation, status: response.status, audioUrl: voice?.audio_url, ttsError: voice?.tts_error?.message }])
    void api.conversations().then(setHistory).catch(() => {})
    if (voice?.audio_url) {
      try {
        const blob = await api.audio(voice.audio_url, session.session_id)
        if (generation !== generationRef.current) return
        const objectUrl = URL.createObjectURL(blob)
        urlsRef.current.push(objectUrl)
        setAudioUrls(items => ({ ...items, [assistantId]: objectUrl }))
      } catch (cause) { if (generation === generationRef.current) setError(errorText(cause)) }
    }
  }, [session])

  const submitText = useCallback(async (text: string, confirmed = false) => {
    const value = text.trim()
    if (!value || !session || busy) return
    const generation = generationRef.current
    const controller = new AbortController()
    abortRef.current = controller
    setError(''); setRetryText(null); setBusy(true); setConfirming(confirmed); setDraft('')
    setMessages(items => [...items, { id: nowId(), role: 'user', channel: 'text', text: value }])
    try { await receive(await api.chat(session.session_id, value, confirmed, controller.signal), 'text', undefined, undefined, generation) }
    catch (cause) { if (generation === generationRef.current && !(cause instanceof DOMException && cause.name === 'AbortError')) { setError(confirmed ? 'The ticket confirmation outcome is uncertain. Check ticket status before trying again.' : errorText(cause)); if (cause instanceof ApiError && cause.status === 404) setSession(null); else if (!confirmed) setRetryText({ text: value, confirmed }) } }
    finally { if (generation === generationRef.current) { setBusy(false); setConfirming(false) } }
  }, [busy, receive, session])

  const submitVoice = useCallback(async (file: File) => {
    if (!session || busy) return
    const issue = validateAudio(file, voiceStatus?.stt.max_bytes)
    if (issue) { setError(issue); return }
    const generation = generationRef.current
    const controller = new AbortController()
    abortRef.current = controller
    const sourceId = nowId()
    setError(''); setBusy(true)
    setMessages(items => [...items, { id: sourceId, role: 'user', channel: 'voice', text: 'Transcribing audio…' }])
    try {
      const response = await api.voiceChat(session.session_id, file, controller.signal)
      await receive(response, 'voice', response.transcript, sourceId, generation)
    } catch (cause) {
      if (generation === generationRef.current) {
        setMessages(items => items.filter(item => item.id !== sourceId))
        if (!(cause instanceof DOMException && cause.name === 'AbortError')) setError(errorText(cause))
        if (cause instanceof ApiError && cause.status === 404) setSession(null)
      }
    } finally { if (generation === generationRef.current) setBusy(false) }
  }, [busy, receive, session, voiceStatus])

  const startRecording = async () => {
    if (!session || busy || recording) return
    const generation = generationRef.current
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') { setError('Microphone recording is unavailable in this browser. Upload an audio file instead.'); return }
    const mimeType = allowedMicTypes.find(type => MediaRecorder.isTypeSupported(type))
    if (!mimeType) { setError('No supported microphone recording format is available. Upload an audio file instead.'); return }
    setError('')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (!session || busy || generation !== generationRef.current) { stream.getTracks().forEach(track => track.stop()); return }
      const recorder = new MediaRecorder(stream, { mimeType })
      streamRef.current = stream; recorderRef.current = recorder; chunksRef.current = []
      recorder.ondataavailable = event => { if (event.data.size) chunksRef.current.push(event.data) }
      recorder.onerror = () => { setError('Recording failed. Please try again or upload an audio file.'); stopRecording() }
      recorder.onstop = () => {
        stream.getTracks().forEach(track => track.stop())
        const blob = new Blob(chunksRef.current, { type: mimeType })
        chunksRef.current = []
        if (blob.size && recordingStartRef.current && generationRef.current === recordingStartRef.current) {
          const extension = mimeType.includes('mp4') ? 'm4a' : mimeType.includes('ogg') ? 'ogg' : 'webm'
          void submitVoice(new File([blob], `recording.${extension}`, { type: mimeType }))
        }
      }
      recordingStartRef.current = generationRef.current
      recorder.start(250)
      setSeconds(0); setRecording(true)
      const started = Date.now()
      timerRef.current = setInterval(() => {
        const elapsed = Math.floor((Date.now() - started) / 1000)
        setSeconds(elapsed)
        if (elapsed >= (voiceStatus?.stt.max_seconds ?? 60)) stopRecording()
      }, 250)
    } catch { setError('Microphone permission was denied or no microphone is available. You can upload audio instead.') }
  }

  const onUpload = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (file) void submitVoice(file)
  }
  const onSubmit = (event: FormEvent) => { event.preventDefault(); void submitText(draft) }
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void submitText(draft) } }
  const toggleAudio = async (id: number) => {
    const element = audioRefs.current[id]
    if (!element) return
    if (playingId === id && !element.paused) { element.pause(); setPlayingId(null); return }
    Object.values(audioRefs.current).forEach(other => { if (other !== element) other?.pause() })
    try { await element.play(); setPlayingId(id) } catch { setError('Playback was blocked. Use the audio controls to play the reply.') }
  }
  const voiceAvailable = !!voiceStatus?.enabled && !!voiceStatus.stt.available
  const latestAssistant = [...messages].reverse().find(item => item.role === 'assistant')
  const pending = latestAssistant?.awaiting && latestAssistant.pending ? latestAssistant : null

  return <div className="app-shell">
    {sidebarOpen && <button className="sidebar-scrim" aria-label="Close navigation" onClick={() => setSidebarOpen(false)} />}
    <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`} aria-label="Main navigation">
      <div className="brand"><span className="brand-mark">N<span>.</span></span><div><strong>northwind <span>labs</span></strong><small>EMPLOYEE EXPERIENCE</small></div><button className="close-sidebar" aria-label="Close navigation" onClick={() => setSidebarOpen(false)}><X size={19} /></button></div>
      <div className="sidebar-section-label">WORKSPACE</div>
      <button className="nav-current nav-button" onClick={() => { setView('chat'); setSidebarOpen(false) }}><AudioLines size={18} /><span>AI Helpdesk</span><span className="nav-dot" /></button>
      <button className="new-conversation" disabled={confirming} onClick={() => { setSidebarOpen(false); void newSession() }}><Plus size={17} /> New conversation</button>
      <div className="sidebar-divider" />
      <div className="sidebar-section-label">YOUR CONVERSATIONS</div>
      <div className="history-list">{history.map(item => <div className="history-item" key={item.conversation_id}><button className={session?.session_id === item.conversation_id ? 'selected' : ''} onClick={() => void openConversation(item.conversation_id)} title={item.title}>{item.title}</button><button aria-label={`Rename ${item.title}`} onClick={() => { const title = window.prompt('Conversation title', item.title); if (title?.trim()) void api.renameConversation(item.conversation_id, title).then(() => api.conversations().then(setHistory)) }}>✎</button><button aria-label={`Delete ${item.title}`} onClick={() => { if (window.confirm(`Delete “${item.title}”?`)) void api.deleteConversation(item.conversation_id).then(async () => { const remaining = await api.conversations(); setHistory(remaining); if (session?.session_id === item.conversation_id) { if (remaining.length) void openConversation(remaining[0].conversation_id); else void newSession() } }) }}>×</button></div>)}</div>
      <button className="sidebar-link" onClick={() => { setView('tickets'); setSidebarOpen(false); void api.tickets().then(setTickets).catch(cause => setError(errorText(cause))) }}>My Tickets</button>
      <button className="sidebar-link" onClick={() => { setView('profile'); setSidebarOpen(false) }}>My Profile</button>
      <div className="session-card"><span className="session-avatar">{employee.employee_id.slice(-2)}</span><div><strong>{employee.full_name}</strong><small>{employee.employee_id} · {employee.department}</small></div></div>
      <button className="sidebar-link" onClick={onLogout}>Logout</button>
      <div className="sidebar-bottom"><div className="sidebar-security"><ShieldCheck size={16} /> HR & IT information only</div><small>Northwind Labs · Internal demo</small></div>
    </aside>
    <main className="main-content">
      <header className="topbar"><div className="topbar-title"><button className="mobile-menu" aria-label="Open navigation" onClick={() => setSidebarOpen(true)}><Menu size={20} /></button><div><span className="eyebrow">NORTHWIND LABS / SUPPORT</span><h1>{view === 'chat' ? 'AI Helpdesk' : view === 'tickets' ? 'My Tickets' : 'My Profile'}</h1><small className="topbar-subtitle">Welcome, {employee.full_name}</small></div></div><div className="topbar-right"><div className="status-group"><span className={`status-pill ${health && readiness?.ready ? 'online' : 'offline'}`} title={health ? readiness?.ready ? 'All backend checks passed' : 'Backend reachable; some dependencies unavailable' : 'Backend unavailable'}><i />{health && readiness?.ready ? 'Services ready' : health ? 'Limited service' : 'Disconnected'}</span><span className={`status-pill ${voiceAvailable && voiceStatus?.tts.available ? 'online' : 'offline'}`} title={voiceAvailable ? voiceStatus?.tts.available ? 'Speech input and output available' : 'Speech input available; reply audio unavailable' : 'Voice unavailable'}><i />Voice {voiceAvailable && voiceStatus?.tts.available ? 'ready' : 'unavailable'}</span></div><span className="topbar-avatar">{employee.employee_id.slice(-2)}</span></div></header>
      {view === 'profile' && <section className="enterprise-panel"><h2>My Profile</h2><dl><dt>Name</dt><dd>{employee.full_name}</dd><dt>Employee ID</dt><dd>{employee.employee_id}</dd><dt>Department</dt><dd>{employee.department ?? 'Not assigned'}</dd><dt>Role</dt><dd>{employee.role}</dd><dt>Work email</dt><dd>{employee.email}</dd></dl></section>}
      {view === 'tickets' && <section className="enterprise-panel"><div className="panel-heading"><h2>My Tickets</h2><button onClick={() => void api.tickets().then(setTickets).catch(cause => setError(errorText(cause)))}>Refresh</button></div>{error && <p role="alert">{error}</p>}{!tickets.length ? <p>No tickets found for your account.</p> : tickets.map(item => <details className="ticket-row" key={item.ticket_id}><summary><strong>{item.subject}</strong><span>{item.status}</span><small>{item.ticket_id} · {new Date(item.created_at).toLocaleString()}</small></summary><p>{item.description}</p></details>)}</section>}
      {view === 'chat' && <>
      <div className="workspace"><div className="conversation-heading"><div><span className="section-kicker">YOUR CONVERSATION</span><h2>How can we help today?</h2><p>Ask about company policies, your records, or IT support.</p></div><div className="conversation-badge"><ShieldCheck size={15} /> Secure demo workspace</div></div>
        {error && <div className="error-banner" role="alert"><span>{error}</span><div><button onClick={() => { setError(''); if (retryText) void submitText(retryText.text, retryText.confirmed); else { void refreshStatus(); if (!session) void newSession() } }}><RotateCcw size={14} /> Retry</button><button aria-label="Dismiss error" onClick={() => setError('')}><X size={16} /></button></div></div>}
        <section className="messages" aria-label="Conversation" aria-live="polite">
          {!messages.length && <div className="welcome"><div className="welcome-icon"><Headphones size={25} /></div><span className="welcome-kicker">WELCOME TO NORTHWIND SUPPORT</span><h3>Answers when you need them.</h3><p>Get help with HR policies, leave, company IT and support tickets. Every policy answer links back to its source.</p><div className="suggestion-grid">{suggestions.map(item => <button key={item.title} disabled={!session || busy} onClick={() => void submitText(item.prompt.replaceAll('E102', employee.employee_id))}><small>{item.category}</small><span>{item.title}<ArrowRight size={16} /></span></button>)}</div></div>}
          {messages.map(item => <article className={`message ${item.role}`} key={item.id}><span className="message-avatar">{item.role === 'assistant' ? 'N' : session?.employee_id?.slice(-2) ?? 'ME'}</span><div className="message-content"><div className="message-meta"><strong>{item.role === 'assistant' ? 'Northwind AI' : 'You'}</strong><span>{item.channel === 'voice' ? 'Voice' : 'Text'}</span></div><div className="message-body">{item.role === 'assistant' ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{item.text}</ReactMarkdown> : <p>{item.text}</p>}</div>{item.role === 'assistant' && <><CitationList citations={item.citations ?? []} />{item.awaiting && item.pending && item.id === pending?.id && <TicketPreview data={item.pending} disabled={busy} onConfirm={() => void submitText('yes', true)} onCancel={() => void submitText('no')} />}{item.ttsError && <p className="inline-note">Spoken reply unavailable: {item.ttsError}</p>}{item.audioUrl && audioUrls[item.id] && <div className="audio-reply"><audio ref={element => { audioRefs.current[item.id] = element }} src={audioUrls[item.id]} controls preload="none" onEnded={() => setPlayingId(null)} aria-label="Spoken assistant reply" /><button type="button" onClick={() => void toggleAudio(item.id)}>{playingId === item.id ? <Pause size={15} /> : <AudioLines size={15} />}{playingId === item.id ? 'Pause' : 'Replay'}</button><button type="button" onClick={() => { const element = audioRefs.current[item.id]; element?.pause(); if (element) element.currentTime = 0; setPlayingId(null) }}><Square size={13} /> Stop</button></div>}</>}</div></article>)}
          {busy && <div className="thinking" role="status"><span className="thinking-dot" /><span>{confirming ? 'Confirming ticket…' : 'Working on your request…'}</span>{!confirming && <button type="button" onClick={() => { abortRef.current?.abort(); setBusy(false); setError('Request cancelled. You can try again.') }}>Cancel</button>}</div>}
          <div ref={messageEndRef} />
        </section>
        <div className="composer-wrap"><form className="composer" onSubmit={onSubmit}><textarea aria-label="Message" placeholder={sessionLoading ? 'Starting demo session…' : session ? 'Ask a question or describe what you need…' : 'Start a new session to continue…'} value={draft} onChange={event => setDraft(event.target.value)} onKeyDown={onKeyDown} maxLength={4000} disabled={!session || busy || recording} rows={2} /><div className="composer-actions"><div><button type="button" className={`tool-button ${recording ? 'recording' : ''}`} aria-label={recording ? 'Stop recording' : 'Start recording'} title={recording ? 'Stop recording' : 'Start recording'} onClick={() => recording ? stopRecording() : void startRecording()} disabled={!session || busy || (!voiceAvailable && !recording)}>{recording ? <Square size={17} /> : <Mic size={18} />}</button><button type="button" className="tool-button" aria-label="Upload audio" title="Upload audio" onClick={() => fileRef.current?.click()} disabled={!session || busy || recording || !voiceAvailable}><Upload size={18} /></button><input ref={fileRef} type="file" accept=".wav,.webm,.ogg,.mp3,.flac,.m4a,audio/*" onChange={onUpload} className="sr-only" aria-label="Choose audio file" />{recording && <span className="recording-time"><i /> Recording {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}</span>}</div><button className="send-button" type="submit" aria-label="Send message" disabled={!draft.trim() || !session || busy || recording}><Send size={17} /></button></div></form><p className="composer-hint"><span><FileAudio size={13} /> Voice: up to {voiceStatus?.stt.max_seconds ?? 60}s · {((voiceStatus?.stt.max_bytes ?? 5_000_000) / 1_000_000).toFixed(0)} MB</span><span>Enter to send · Shift+Enter for a new line</span></p></div>
      </div></>}
    </main>
  </div>
}

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : 'The request could not be completed. Please try again.'
}
