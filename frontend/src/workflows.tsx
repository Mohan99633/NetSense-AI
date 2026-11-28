import { useCallback, useEffect, useRef, useState } from 'react'
import { Activity, ArrowDownToLine, ArrowRight, Check, ChevronRight, CircleHelp, Clock, ListChecks } from 'lucide-react'
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { dateTime, format, pretty, request, time } from './api'
import { useData, useJob } from './hooks'

type Readiness = { platform: string; monitor: string; checks: { name: string; observed: boolean; detail: string }[] }
type Evidence = { check: string; layer: string; status: string; observation: string | null; metrics: Record<string, unknown> | null }
type Comparison = { comparable_context: boolean; checks: { layer: string; before: string; after: string; before_metrics: Evidence['metrics']; after_metrics: Evidence['metrics']; delta: Record<string, number>; outcome: string }[] }
type Investigation = { id: string; timestamp: string; wait_seconds: number; action: string | null; suggested_action: string; options: Record<string, string>; baseline_status: string; baseline: Evidence[]; followup_status: string | null; comparison: Comparison | null }

function Status({ value }: { value: string }) {
  return <span className={`pill status ${value.toLowerCase()}`}>{pretty(value)}</span>
}
function Problem({ error }: { error?: string }) {
  return error ? <p className="error" role="alert">{error}</p> : null
}
function Metrics({ values }: { values: Evidence['metrics'] }) {
  if (!values || !Object.keys(values).length) return null
  return <span className="observations">{Object.entries(values).map(([key, value]) =>
    <span key={key}>{pretty(key)} <b>{Array.isArray(value) ? value.join(', ') : typeof value === 'number' ? format(value, 2) : String(value ?? '—')}</b></span>
  )}</span>
}

export function HardwareReadiness({ revision }: { revision?: string }) {
  const { data, error, refresh } = useData<Readiness>('/system/readiness')
  const [open, setOpen] = useState(false)
  useEffect(() => { if (revision) void refresh() }, [revision, refresh])
  const observed = data?.checks.filter(check => check.observed).length
  return <section className="panel readiness">
    <button className="readiness-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
      <span className="metric-icon"><ListChecks size={18}/></span>
      <span><b>Measurement readiness</b><small>{data ? `${data.platform} · ${observed} of ${data.checks.length} capabilities observed` : 'Checking this host'}</small></span>
      <ChevronRight size={18} className={open ? 'turned' : ''}/>
    </button>
    {open && <div className="readiness-body"><Problem error={error}/>{data?.checks.map(check =>
      <div className="readiness-row" key={check.name}>
        <span className={check.observed ? 'observed-icon' : 'pending-icon'}>{check.observed ? <Check size={15}/> : <CircleHelp size={15}/>}</span>
        <div><b>{check.name}</b><p>{check.detail}</p></div>
        <Status value={check.observed ? 'Observed' : 'Unavailable'}/>
      </div>
    )}</div>}
  </section>
}

export function Guided() {
  const history = useData<Investigation[]>('/investigations')
  const [current, setCurrent] = useState<Investigation>()
  const [choice, setChoice] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const id = current?.id
  const running = current?.baseline_status === 'RUNNING' || current?.followup_status === 'RUNNING'

  const waiting = !current?.followup_status && !!current?.wait_seconds
  const polling = running || waiting
  useEffect(() => {
    if (!id || !polling) return
    let stopped = false
    let timer: number
    async function poll() {
      try {
        const result = await request<Investigation>('/investigations/' + id)
        if (stopped) return
        setCurrent(result)
        setError('')
        if (result.baseline_status !== 'RUNNING' && result.followup_status !== 'RUNNING' && (result.followup_status || !result.wait_seconds)) {
          void history.refresh()
          return
        }
      } catch (problem) {
        if (!stopped) setError(String(problem))
      }
      if (!stopped) timer = window.setTimeout(poll, 750)
    }
    timer = window.setTimeout(poll, 750)
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [id, polling, history.refresh])

  async function apply(followup: boolean) {
    setBusy(true)
    setError('')
    try {
      if (followup && current) {
        setCurrent(await request('/investigations/' + current.id + '/verify', 'POST', { action: choice || current.suggested_action }))
      } else {
        setChoice('')
        setCurrent(await request('/investigations', 'POST'))
      }
      void history.refresh()
    } catch (problem) { setError(String(problem)) }
    finally { setBusy(false) }
  }

  const canVerify = current && !current.followup_status && !['RUNNING', 'EXPIRED', 'CANCELLED', 'ERROR'].includes(current.baseline_status)
  const stage = !current || current.baseline_status === 'RUNNING' ? 0 : current.comparison || current.followup_status ? 2 : 1
  return <>
    <div className="page-head"><div><h1>Guided troubleshooting</h1><p>Investigate an intermittent disconnect and verify whether a change helped.</p></div>
      <button className="primary" disabled={busy || running} onClick={() => void apply(false)}><Activity size={16}/> Capture baseline</button></div>
    <Problem error={error || history.error}/>
    <div className="investigation-steps" aria-label="Investigation progress">
      {['Capture baseline', 'Try one change', 'Verify results'].map((label, index) =>
        <div className={index === stage ? 'current' : ''} key={label} aria-current={index === stage ? 'step' : undefined}><span>{index < stage ? <Check size={14}/> : index + 1}</span>{label}</div>)}
    </div>
    <div className="two-columns">
      <section className="panel padded"><div className="panel-head"><h2>Baseline evidence</h2>{current && <Status value={current.baseline_status}/>}</div>
        {!current?.baseline.length && <div className="empty">{running ? 'Running checks on this host…' : 'Capture a baseline while the problem is happening.'}</div>}
        {current?.baseline.map(row => <article className="evidence-row" key={row.check}><div><b>{row.layer}</b><Status value={row.status}/></div><p>{row.observation}</p><Metrics values={row.metrics}/></article>)}
      </section>
      <section className="panel padded"><div className="panel-head"><h2>One change and a retest</h2>{current?.followup_status && <Status value={current.followup_status}/>}</div>
        {canVerify ? <>
          <p>Try the suggested change, then repeat the same checks to compare outcomes.</p>
          <fieldset className="choices"><legend>Change you tried</legend>
            {Object.entries(current.options).map(([key, description]) => <label key={key}><input type="radio" name="change" checked={(choice || current.suggested_action) === key} onChange={() => setChoice(key)}/><span>{description}{key === current.suggested_action && <small>Suggested</small>}</span></label>)}
          </fieldset>
          <button className="primary" disabled={busy || waiting} onClick={() => void apply(true)}>Verify after change <ArrowRight size={15}/></button>{waiting && <p className="subtle" aria-live="polite">Next run available in {current.wait_seconds}s</p>}
        </> : <div className="empty">{current?.action ? current.options[current.action] : 'Suggested changes appear after the baseline finishes.'}</div>}
        {current?.comparison && <p>{current.comparison.comparable_context ? 'Changes are follow-up minus baseline. Intermittent issues may need several observations.' : 'The observed path or test settings changed. Pass and fail differences are inconclusive.'}</p>}
      </section>
    </div>
    {current?.comparison && <section className="panel padded"><h2>Before and after</h2><div className="table-wrap"><table><thead><tr><th>Layer</th><th>Baseline</th><th>Follow-up</th><th>Outcome and change</th></tr></thead><tbody>
      {current.comparison.checks.map(check => <tr key={check.layer}><td>{check.layer}</td><td><Status value={check.before}/><Metrics values={check.before_metrics}/></td><td><Status value={check.after}/><Metrics values={check.after_metrics}/></td><td>{check.outcome}<Metrics values={Object.fromEntries(Object.entries(check.delta).map(([key, value]) => [key, `${value > 0 ? "+" : ""}${format(value, 2)}`]))}/></td></tr>)}
    </tbody></table></div></section>}
    {!!history.data?.length && <section className="panel padded"><h2>Recent investigations</h2><div className="inline">{history.data.map(item =>
      <button className="secondary" key={item.id} disabled={busy || running} onClick={() => { setCurrent(item); setChoice(''); setError('') }}><Clock size={14}/> {dateTime(item.timestamp)}</button>)}</div></section>}
  </>
}

const graphMetrics = { latency_ms: 'Latency (ms)', loss_percent: 'Packet loss (%)', signal_dbm: 'Wi-Fi signal (dBm)', download_mbps: 'Download (Mbps)' } as const
type GraphMetric = keyof typeof graphMetrics
type ReplayEvent = {
  timestamp: string
  headline: string
  category: string
  type: string
  detail?: Record<string, unknown> | null
}
type ReplayData = { start: string; end: string; samples: (Record<GraphMetric, number | null> & { timestamp: string; interface: string | null; connected: boolean | null })[]; events: ReplayEvent[] }
const recentRanges = [15, 30, 60] as const
const serviceTypes = new Set(['service_failed', 'service_recovered'])
const connectionTypes = new Set(['link_up', 'link_down', 'link_unknown', 'interface_changed', 'access_point_changed'])
type Capture = { id: string; start: string; end: string; scenario: string; label: string; sample_count: number; interface: string | null }
type FieldResult = { healthy_observed_hours: number; false_alerts_per_healthy_hour: number; raw_normal_flag_rate: number; issue_sessions_with_rule_findings: number; issue_sessions_detected: number; issue_sessions_total: number; normal_samples_scored: number }
const scenarios = { wifi: 'Wi-Fi', ethernet: 'Ethernet', sleep_resume: 'Sleep / resume', adapter_change: 'Adapter change', roaming: 'Roaming', other: 'Other' }

function localInput(date: Date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000)
  return local.toISOString().slice(0, 19)
}

function recentWindow(minutes: number) {
  const end = new Date(Math.floor(Date.now() / 1000) * 1000)
  return { start: new Date(end.getTime() - minutes * 60000), end }
}

function ReplaySummary({ data, onEvidence }: { data: ReplayData; onEvidence: (index: number) => void }) {
  let service = -1
  let connection = -1
  let latestGap = -1
  let gaps = 0
  for (const [index, event] of data.events.entries()) {
    if (serviceTypes.has(event.type)) service = index
    if (connectionTypes.has(event.type)) connection = index
    if (event.type === 'collection_resumed') {
      latestGap = index
      gaps++
    }
  }
  const rows = [
    { title: 'Configured service', index: service },
    { title: 'Network connection', index: connection },
    { title: 'Data collection', index: latestGap },
  ]
  return <section className="panel padded replay-summary" aria-labelledby="replay-summary-heading">
    <div className="panel-head">
      <h2 id="replay-summary-heading">Incident summary</h2>
      <p>{data.samples.length} {data.samples.length === 1 ? 'sample' : 'samples'} · {gaps} {gaps === 1 ? 'gap' : 'gaps'}</p>
    </div>
    <div className="replay-summary-grid">
      {rows.map(({ title, index }) => {
        const event = data.events[index]
        return <article key={title}>
          <h3>{title}</h3>
          {event ? <>
            <p>{event.headline}</p>
            <time dateTime={event.timestamp}>{dateTime(event.timestamp)}</time>
            <button className="text-button" type="button" aria-label={'View evidence for ' + title.toLowerCase()} onClick={() => onEvidence(index)}>
              View evidence <ArrowRight size={14}/>
            </button>
          </> : <p className="subtle">No change recorded in this window.</p>}
        </article>
      })}
    </div>
  </section>
}

export function IncidentReplay({ autoLoadRecent = false }: { autoLoadRecent?: boolean }) {
  const [initial] = useState(() => recentWindow(15))
  const [start, setStart] = useState(() => localInput(initial.start))
  const [end, setEnd] = useState(() => localInput(initial.end))
  const [preset, setPreset] = useState<number>()
  const [data, setData] = useState<ReplayData>()
  const [metric, setMetric] = useState<GraphMetric>('download_mbps')
  const [selectedIndex, setSelectedIndex] = useState<number>()
  const [focusIndex, setFocusIndex] = useState<number>()
  const [filter, setFilter] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef<AbortController | null>(null)

  const load = useCallback(async (from: Date, to: Date) => {
    pending.current?.abort()
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError('')
    setData(undefined)
    setSelectedIndex(undefined)
    setFocusIndex(undefined)
    setFilter('')
    try {
      const query = new URLSearchParams({ start: from.toISOString(), end: to.toISOString() })
      const result = await request<ReplayData>('/replay?' + query, 'GET', undefined, controller.signal)
      if (!controller.signal.aborted) setData(result)
    } catch (problem) {
      if (!controller.signal.aborted) setError(String(problem))
    } finally {
      if (!controller.signal.aborted) {
        pending.current = null
        setBusy(false)
      }
    }
  }, [])

  const loadRecent = useCallback((minutes: number) => {
    const range = recentWindow(minutes)
    setStart(localInput(range.start))
    setEnd(localInput(range.end))
    setPreset(minutes)
    void load(range.start, range.end)
  }, [load])

  useEffect(() => {
    if (autoLoadRecent) loadRecent(15)
    return () => pending.current?.abort()
  }, [autoLoadRecent, loadRecent])

  useEffect(() => {
    if (focusIndex === undefined) return
    document.getElementById('replay-event-' + focusIndex)?.focus()
    setFocusIndex(undefined)
  }, [focusIndex, filter])

  function viewEvidence(index: number) {
    if (!data) return
    setFilter(data.events[index].category)
    setSelectedIndex(index)
    setFocusIndex(index)
  }

  const gapTimestamps = new Set(data?.events.filter(event => event.type === 'collection_resumed').map(event => event.timestamp))
  const series = data?.samples.map((row, index, rows) => ({
    at: Date.parse(row.timestamp),
    value: row[metric],
    // Break the line across an interface change or a gap in collection.
    breakBefore: index > 0 && (rows[index - 1].interface !== row.interface || gapTimestamps.has(row.timestamp)),
  })).flatMap((row, index, rows) => row.breakBefore
    ? [{ at: (row.at + rows[index - 1].at) / 2, value: null }, row] : [row])
  const events = data?.events.map((event, index) => ({ event, index })).filter(({ event }) => !filter || event.category === filter)
  const selected = selectedIndex === undefined ? undefined : data?.events[selectedIndex]
  return <>
    <div className="page-head"><div><h1>Incident replay</h1><p>Review link changes, measurements, and test results in the same time window.</p></div></div>
    <form className="panel padded replay-controls" onSubmit={event => {
      event.preventDefault()
      setPreset(undefined)
      void load(new Date(start), new Date(end))
    }}>
      <div className="segmented replay-presets" role="group" aria-label="Recent replay windows">
        {recentRanges.map(minutes => <button type="button" key={minutes} aria-pressed={preset === minutes} className={preset === minutes ? 'selected' : undefined} onClick={() => loadRecent(minutes)}>
          Last {minutes} minutes
        </button>)}
      </div>
      <label className="field">Start (local time)<input type="datetime-local" step={1} required value={start} onChange={event => { setStart(event.target.value); setPreset(undefined) }}/></label>
      <label className="field">End (local time)<input type="datetime-local" step={1} required value={end} onChange={event => { setEnd(event.target.value); setPreset(undefined) }}/></label>
      <button className="primary" disabled={busy}>Load window</button>
    </form>
    <Problem error={error}/>
    {busy && <div className="panel padded empty" role="status">Loading replay…</div>}
    {data ? <>
      <ReplaySummary data={data} onEvidence={viewEvidence}/>
      <section className="panel padded"><div className="panel-head"><div><h2>Recorded measurements</h2><p>{data.samples.length} samples · {dateTime(data.start)} to {dateTime(data.end)}</p></div>
        <a className="secondary" href={'/api/v1/replay?' + new URLSearchParams({ start: data.start, end: data.end, download: 'true' })}><ArrowDownToLine size={15}/> Download redacted replay</a></div>
        <label className="field replay-select">Chart metric<select value={metric} onChange={e => setMetric(e.target.value as GraphMetric)}>{Object.entries(graphMetrics).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        {selected && <p className="subtle replay-selection">Selected event at <time dateTime={selected.timestamp}>{dateTime(selected.timestamp)}</time></p>}
        {series?.some(row => row.value !== null) ? <div className="chart replay-chart"><ResponsiveContainer width="100%" height="100%">
          <LineChart data={series} margin={{ top: 8, right: 20, bottom: 0, left: 4 }}>
            <CartesianGrid vertical={false} stroke="#e5e0db"/><XAxis dataKey="at" type="number" domain={[Date.parse(data.start), Date.parse(data.end)]} tickFormatter={value => time(new Date(value).toISOString())}/>
            <YAxis width={54} domain={['auto','auto']}/><Tooltip labelFormatter={value => dateTime(new Date(Number(value)).toISOString())}/>
            {selected && <ReferenceLine x={Date.parse(selected.timestamp)} stroke="#B4182D" strokeDasharray="4 4"/>}
            <Line dataKey="value" name={graphMetrics[metric]} stroke="#54162B" strokeWidth={2} dot={series.length < 30} isAnimationActive={false}/>
          </LineChart>
        </ResponsiveContainer></div> : <div className="empty">No {graphMetrics[metric].split(' (')[0].toLowerCase()} samples were captured in this window.</div>}
      </section>
      <section className="panel padded"><div className="panel-head"><h2>Event timeline</h2><label className="field">Show events<select value={filter} onChange={e => setFilter(e.target.value)}><option value="">All events</option>{[...new Set(data.events.map(event => event.category))].map(category => <option key={category}>{category}</option>)}</select></label></div>
        {events?.length ? <ol className="timeline">{events.map(({event, index}) => <li key={index}><button id={'replay-event-' + index} onClick={() => setSelectedIndex(index)} aria-pressed={selectedIndex === index}><time dateTime={event.timestamp}>{time(event.timestamp)}</time><span>{event.headline}<Metrics values={event.detail ?? null}/></span><Status value={event.category}/></button></li>)}</ol> : <div className="empty">No matching events in this window.</div>}
      </section>
    </> : !busy && !error && <section className="panel padded"><div className="empty">Load a window around the time something went wrong.</div></section>}
    <FieldValidation window={data}/>
  </>
}

function FieldValidation({ window: replay }: { window?: ReplayData }) {
  const job = useJob()
  const sessions = useData<Capture[]>('/field-sessions')
  const [scenario, setScenario] = useState('wifi')
  const [label, setLabel] = useState('healthy')
  const [selected, setSelected] = useState<string[]>([])
  const [result, setResult] = useState<FieldResult>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function operate(action: 'capture' | 'evaluate' | 'remove', key?: string) {
    setBusy(true); setError('')
    try {
      if (action === 'capture' && replay) {
        await request('/field-sessions', 'POST', { start: replay.start, end: replay.end, label, scenario })
        await sessions.refresh()
      } else if (action === 'remove' && key) {
        const response = await fetch('/api/v1/field-sessions/' + encodeURIComponent(key), { method: 'DELETE' })
        if (!response.ok) throw new Error('Could not remove session')
        setSelected(items => items.filter(id => id !== key))
        setResult(undefined)
        await sessions.refresh()
      } else if (action === 'evaluate') {
        setResult(undefined)
        setResult(await job.run<FieldResult>('/field-sessions/evaluate', { sessions: selected }))
      }
    } catch (problem) { setError(String(problem)) }
    finally { setBusy(false) }
  }
  return <section className="panel padded">
    <h2>Hardware validation sessions</h2>
    <p className="subtle">Label a measured window using what you observed on this host. Select at least three sessions from a single interface, with a healthy baseline first and later healthy and issue sessions.</p>
    <Problem error={error || sessions.error}/>
    <div className="replay-controls">
      <label className="field">Scenario<select value={scenario} onChange={e => setScenario(e.target.value)}>{Object.entries(scenarios).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
      <label className="field">Observed condition<select value={label} onChange={e => setLabel(e.target.value)}><option value="healthy">Healthy</option><option value="issue">Issue observed</option></select></label>
      <button className="secondary" disabled={busy || (replay?.samples.length ?? 0) < 3} onClick={() => void operate('capture')}>Save loaded window</button>
    </div>
    {!sessions.data?.length ? <div className="empty">No labeled sessions saved on this host.</div> : <>
      <div className="capture-list">{sessions.data.map(session => <div key={session.id}>
        <label><input type="checkbox" disabled={busy || (!selected.includes(session.id) && selected.length >= 12)} checked={selected.includes(session.id)} onChange={event => { setResult(undefined); setSelected(items => event.target.checked ? [...items, session.id] : items.filter(id => id !== session.id)) }}/>
          <span><b>{scenarios[session.scenario as keyof typeof scenarios]}</b> · {pretty(session.label)}<small>{dateTime(session.start)} · {session.sample_count} samples · {session.interface ?? 'Multiple or unknown interfaces'}</small></span></label>
        <button className="text-button" disabled={busy} onClick={() => void operate('remove', session.id)}>Remove label</button>
      </div>)}</div>
      <button className="primary" disabled={busy || selected.length < 3} onClick={() => void operate('evaluate')}>Evaluate selected sessions</button>
      {job.canCancel && <button className="secondary" onClick={job.cancel}>Cancel evaluation</button>}
    </>}
    {result && <dl className="details field-evaluation">
      <div><dt>False model alerts per healthy observed hour</dt><dd>{format(result.false_alerts_per_healthy_hour, 3)}</dd></div>
      <div><dt>Healthy hours scored</dt><dd>{format(result.healthy_observed_hours, 4)}</dd></div>
      <div><dt>Raw model flag rate</dt><dd>{format(result.raw_normal_flag_rate * 100, 2)}% of {result.normal_samples_scored} healthy samples</dd></div>
      <div><dt>Issue sessions with rule findings</dt><dd>{result.issue_sessions_with_rule_findings} of {result.issue_sessions_total}</dd></div>
      <div><dt>Issue sessions without rule findings</dt><dd>{result.issue_sessions_total - result.issue_sessions_with_rule_findings}</dd></div>
      <div><dt>Issue sessions with experimental model alerts</dt><dd>{result.issue_sessions_detected} of {result.issue_sessions_total}</dd></div>
      <div><dt>Issue sessions missed by the model</dt><dd>{result.issue_sessions_total - result.issue_sessions_detected}</dd></div>
    </dl>}
  </section>
}
