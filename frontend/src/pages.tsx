import { useEffect, useState, type ReactNode } from 'react'
import { Activity, ArrowRight, CircleAlert, Cpu, Download, FlaskConical, Radio, Send, Wifi } from 'lucide-react'
import { AreaChart, Area, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { type Capabilities, type Device, type Finding, type HealthWeights, type Measurement, type Run, type Settings as Config, type SimConfig, type Simulation, type Test, type Wifi as WifiReading, dateTime, format, pretty, request } from './api'
import { useData, useJob } from './hooks'

function Head({title,description,action}:{title:string;description:string;action?:ReactNode}) {
  return <div className="page-head"><div><h1>{title}</h1><p>{description}</p></div>{action}</div>
}
function ErrorMessage({message}:{message?:string}) {
  return message ? <div className="error" role="alert"><CircleAlert size={17}/>{message}</div> : null
}
function Empty({children}:{children:ReactNode}) { return <div className="empty">{children}</div> }
function Badge({status}:{status:string}) { return <span className={`pill status ${status.toLowerCase()}`}>{pretty(status)}</span> }
function Table({heads,children}:{heads:string[];children:ReactNode}) { return <div className="table-wrap"><table><thead><tr>{heads.map(head=><th scope="col" key={head}>{head}</th>)}</tr></thead><tbody>{children}</tbody></table></div> }

type Networks = {status:string;reason?:string;networks:WifiReading[];connected?:WifiReading}
type Channels = {basis:string;recommendation:{candidates:number[];basis:string}|null;channels:{band:string;channel:number;visible:number}[]}
export function Analyzer({latest}:{latest?:Measurement}) {
  const nearby=useData<Networks>('/wifi/networks')
  const channels=useData<Channels>('/wifi/channels')
  const history=useData<Measurement[]>('/network/history?limit=100')
  const wifi=latest?.wifi ?? nearby.data?.connected
  const sameInterface = (history.data ?? []).filter(row => row.interface === latest?.interface)
  const usePercent = !sameInterface.some(row => row.signal_dbm != null)
  const unit = usePercent ? '%' : ' dBm'
  const signal = sameInterface.map(row => ({time: new Date(row.timestamp).toLocaleTimeString(), signal: usePercent ? row.wifi?.signal_percent : row.signal_dbm}))
  return <><Head title="Wi-Fi Analyzer" description="Inspect your connected access point and nearby networks from the OS cache." action={<button className="secondary" onClick={()=>{void nearby.refresh();void channels.refresh();void history.refresh()}}><Radio size={17}/> Refresh</button>}/>
  <ErrorMessage message={nearby.error || channels.error || history.error}/>
  <div className="two-columns"><section className="panel padded"><h2>Connected Wi-Fi</h2>{wifi?.status==='available'? <dl className="details">{Object.entries(wifi).filter(([key])=>key!=='status').map(([key,value])=><div key={key}><dt>{pretty(key)}</dt><dd>{value??'Unavailable'}</dd></div>)}</dl>:<Empty>{wifi?.reason ?? 'Waiting for adapter details'}</Empty>}</section>
  <section className="panel padded"><h2>Signal history</h2>{signal.some(row=>row.signal!=null)?<div className="chart"><ResponsiveContainer><AreaChart data={signal}><XAxis dataKey="time" minTickGap={50}/><YAxis unit={unit} domain={usePercent?[0,100]:[-100,0]}/><Tooltip/><Area dataKey="signal" stroke="#B4182D" fill="#f8e1dc" isAnimationActive={false}/></AreaChart></ResponsiveContainer></div>:<Empty>No signal readings are available.</Empty>}</section></div>
  <section className="panel padded"><h2>Channel distribution</h2><p className="subtle">BSS counts describe visible access points. Airtime utilization requires a separate measurement.</p>{channels.data?.channels.length?<div className="chart"><ResponsiveContainer><BarChart data={channels.data.channels.map(row=>({...row,label:`${row.band} / ${row.channel}`}))}><CartesianGrid vertical={false} stroke="#e5e0db"/><XAxis dataKey="label"/><YAxis allowDecimals={false}/><Tooltip/><Bar dataKey="visible" fill="#B4182D"/></BarChart></ResponsiveContainer></div>:<Empty>No channel observations available.</Empty>}{channels.data?.recommendation&&<p>Estimated 2.4 GHz candidates: {channels.data.recommendation.candidates.join(', ')}. {channels.data.recommendation.basis}</p>}</section>
  <section className="panel padded"><h2>Visible access points</h2>{nearby.data?.networks.length?<Table heads={['SSID','BSSID','Channel','Frequency','Signal','Security']}>{nearby.data.networks.map((item,i)=><tr key={`${item.bssid}-${i}`}><td>{item.ssid || 'Hidden'}</td><td className="mono">{item.bssid}</td><td>{item.channel??'—'}</td><td>{item.frequency_mhz != null ? format(item.frequency_mhz) + ' MHz' : item.band ?? '—'}</td><td>{format(item.signal_percent)}%</td><td>{item.security||'Unavailable'}</td></tr>)}</Table>:<Empty>{nearby.data?.reason ?? (nearby.data?'No access points in the OS cache.':'Loading access points…')}</Empty>}</section></>
}

function Exports({id}:{id:string}) {
  return <div className="inline exports">{['json','csv','html'].map(ext=><a className="secondary" key={ext} href={`/api/v1/reports/${encodeURIComponent(id)}/${ext}`}><Download size={13}/>{ext.toUpperCase()}</a>)}</div>
}
export function Testing() {
  const catalog=useData<Test[]>('/tests')
  const runs=useData<Run[]>('/tests/runs')
  const [selected,setSelected]=useState(['interface','gateway','dns','tcp','http','tls'])
  const [run,setRun]=useState<Run>()
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [retries,setRetries]=useState(0)
  const [watchProbes, setWatchProbes] = useState(6)
  const [watchInterval, setWatchInterval] = useState(5)
  useEffect(() => {
    if (run?.status !== 'RUNNING') return
    const id = run.id
    let stopped = false
    let timer: number
    async function poll() {
      try {
        const next = await request<Run>('/tests/runs/' + id)
        if (stopped) return
        setRun(current => current?.id === id && current.status === 'RUNNING' ? next : current)
        if (next.status !== 'RUNNING') {
          void runs.refresh()
          return
        }
      } catch (problem) {
        if (!stopped) setError(String(problem))
      }
      if (!stopped) timer = window.setTimeout(poll, 500)
    }
    timer = window.setTimeout(poll, 500)
    return () => {
      stopped = true
      window.clearTimeout(timer)
    }
  }, [run?.status, run?.id, runs.refresh])
  const start=async()=>{
    setBusy(true);setError('')
    try {setRun(await request('/tests/run','POST',{checks:selected,retries,watch_probes:watchProbes,watch_interval_seconds:watchInterval}));void runs.refresh()}
    catch(e){setError(String(e))}finally{setBusy(false)}
  }
  const cancel=async()=>{
    if (!run) return
    setBusy(true)
    try {setRun(await request('/tests/runs/'+run.id+'/cancel','POST'));void runs.refresh()}
    catch(e){setError(String(e))}finally{setBusy(false)}
  }
  return <><Head title="Network Testing" description="Run bounded diagnostic checks against your local network and configured service."/><ErrorMessage message={error||catalog.error||runs.error}/>
  <div className="two-columns"><section className="panel padded"><h2>Configure a test suite</h2><div className="check-list">{catalog.data?.map(check=><label key={check.id}><input type="checkbox" checked={selected.includes(check.id)} onChange={e=>setSelected(items=>e.target.checked?[...items,check.id]:items.filter(id=>id!==check.id))}/><span><b>{check.name}</b><small>{check.expected}</small></span></label>)}</div>
  {selected.includes('service_watch') && <div className="fields"><label className="field">Probes<select value={watchProbes} onChange={e=>setWatchProbes(Number(e.target.value))}>{[6,30,120,1440].map(n=><option key={n}>{n}</option>)}</select></label><label className="field">Seconds between probes<select value={watchInterval} onChange={e=>setWatchInterval(Number(e.target.value))}>{[2,5,30,60].map(n=><option key={n}>{n}</option>)}</select></label></div>}
  <div className="inline"><label className="field compact">Retries<select value={retries} onChange={e=>setRetries(Number(e.target.value))}><option>0</option><option>1</option><option>2</option></select></label><button className="primary" disabled={!selected.length||busy||run?.status==='RUNNING'} onClick={()=>void start()}><FlaskConical size={16}/> Run suite</button></div></section>
  <section className="panel padded"><div className="panel-head"><h2>{run?'Suite results':'Execution progress'}</h2>{run && <Badge status={run.status}/>}</div>{run?<><p>{run.results.length} / {run.checks.length} checks recorded</p><progress value={run.results.length} max={run.checks.length}/>{run.current && <p>{run.current.result.observed} of {run.current.result.planned} service probes · {run.current.result.failures} failed</p>}{run.status==='RUNNING'?<button className="secondary" disabled={busy} onClick={()=>void cancel()}>Cancel run</button>:<Exports id={run.id}/>}
  <div className="result-list">{run.results.map(result=><article key={result.check}><div><b>{result.name}</b><Badge status={result.status}/></div><small>{result.target} · {format(result.duration_ms)} ms</small>{result.result && (result.check === 'service_watch' ? <WatchResult result={result.result}/> : <p className="mono">{JSON.stringify(result.result)}</p>)}{result.explanation&&<p>{result.explanation} {result.recommendation}</p>}</article>)}</div></>:<Empty>Select checks and run a suite to see results here.</Empty>}</section></div>
  <section className="panel padded"><h2>Execution history</h2>{runs.data?.length?<Table heads={['Started','Status','Checks','Duration','Result']}>{runs.data.map(row=><tr key={row.id}><td>{dateTime(row.started_at)}</td><td><Badge status={row.status}/></td><td>{row.checks.length}</td><td>{format(row.duration_ms)} ms</td><td><button className="text-button" onClick={()=>setRun(row)}>Open <ArrowRight size={15}/></button></td></tr>)}</Table>:<Empty>{runs.data?'No recorded runs yet.':'Loading run history…'}</Empty>}</section></>
}

function WatchResult({result}: {result: Record<string, unknown>}) {
  const summary = Object.entries(result).filter(([key]) => key !== 'transitions')
  const transitions = result.transitions as {probe: number; observed_at: string; healthy: boolean; http_status: number | null}[] | undefined
  return <>
    <dl className="details">
      {summary.map(([key, value]) => <div key={key}><dt>{pretty(key)}</dt><dd>{value == null ? '—' : typeof value === 'boolean' ? (value ? 'Yes' : 'No') : String(value)}</dd></div>)}
    </dl>
    {!!transitions?.length && <details>
      <summary>Service timeline</summary>
      <Table heads={['Probe', 'Observed', 'Status', 'HTTP']}>
        {transitions.map(item => <tr key={item.probe}>
          <td>{item.probe}</td><td>{dateTime(item.observed_at)}</td>
          <td>{item.healthy ? 'Healthy' : 'Failed'}</td><td>{item.http_status ?? 'No response'}</td>
        </tr>)}
      </Table>
    </details>}
  </>
}

type ModelState={state:string;version:string|null;samples:number;minimum_samples:number;features:string[];interface:string|null}
type Evaluation={precision:number;recall:number;f1:number;false_positive_rate:number;confusion_matrix:number[][];inference_ms:number;evaluation_samples:number;training_samples:number;alert_policy:{false_alerts_per_healthy_hour:number;healthy_observed_hours:number;scenarios_detected:number;scenarios_total:number}}
function Findings({items}:{items:Finding[]}) {
  return items.length?<div className="result-list">{items.map((item,i)=><article key={item.code+i}><div><b>{item.title}</b><Badge status={item.severity}/></div>{item.timestamp&&<small>{dateTime(item.timestamp)}</small>}<p>{item.hypothesis} {item.alternatives.join(' ')}</p><p><b>Evidence</b> <span className="mono">{JSON.stringify(item.evidence)}</span></p><p>{item.action} Verify with {item.verification}. Confidence: {item.confidence.toLowerCase()}.</p></article>)}</div>:<Empty>No findings available.</Empty>
}
export function Diagnostics({latest}:{latest?:Measurement}) {
  const job = useJob()
  const model=useData<ModelState>('/ml/status')
  const incident=useData<{history:Finding[]}>('/diagnostics')
  const [evaluation,setEvaluation]=useState<Evaluation>()
  const [error,setError]=useState('')
  const [busy,setBusy]=useState('')
  async function operate(action:'train'|'evaluate'){
    setBusy(action);setError('')
    try{if(action==='train'){await job.run('/ml/train');await model.refresh()}else{setEvaluation(await job.run<Evaluation>('/ml/evaluate'))}}
    catch(e){setError(String(e))}finally{setBusy('')}
  }
  return <><Head title="AI Diagnostics" description="Investigate network anomalies, evidence and possible causes." action={<button className="secondary" onClick={()=>void incident.refresh()}>Refresh history</button>}/><ErrorMessage message={error||model.error||incident.error}/>
  <div className="two-columns"><section className="panel padded"><h2>Latest findings</h2>{latest?.model&&<p>Isolation Forest score {format(latest.model.score,4)} · {latest.model.alert_active?'Corroborated alert':latest.model.anomaly?'Unconfirmed signal':'Within model baseline'}</p>}<Findings items={latest?.diagnostics??[]}/></section>
  <section className="panel padded"><div className="panel-head"><h2>Isolation Forest</h2><Badge status={model.data?.state??'Loading'}/></div><p className="subtle">Live training requires at least {model.data?.minimum_samples??'—'} observations on two varying features from the same interface.</p>{model.data?.version&&<p>{model.data.version} · {model.data.samples} samples · {model.data.features.map(pretty).join(', ')}</p>}
  <div className="inline"><button className="primary" disabled={!!busy} onClick={()=>void operate('train')}>{busy==='train'?'Training…':'Train live model'}</button><button className="secondary" disabled={!!busy} onClick={()=>void operate('evaluate')}>{busy==='evaluate'?'Evaluating…':'Evaluate synthetic data'}</button>{job.canCancel && <button className="secondary" onClick={job.cancel}>Cancel operation</button>}</div>
  {evaluation&&<div className="evaluation"><Badge status="SIMULATED"/><dl className="details">{Object.entries(evaluation).filter(([key])=>key!=='alert_policy').map(([key,value])=><div key={key}><dt>{pretty(key)}</dt><dd>{typeof value==='number'?format(value,3):JSON.stringify(value)}</dd></div>)}</dl><p>Alert policy: {format(evaluation.alert_policy.false_alerts_per_healthy_hour, 2)} false alerts per healthy hour across {evaluation.alert_policy.healthy_observed_hours} simulated hours. Detected {evaluation.alert_policy.scenarios_detected} of {evaluation.alert_policy.scenarios_total} sustained scenarios.</p></div>}</section></div>
  <section className="panel padded"><h2>Incident history</h2><Findings items={incident.data?.history??[]}/></section></>
}

const initialSim:SimConfig={seed:42,clients:8,access_points:2,seconds:12,bandwidth_mbps:35,packet_rate:12,distance_m:14,path_loss_exponent:2.3,reference_signal_dbm:-37,access_point_capacity:10,loss:.08,delay_ms:65,jitter_ms:14,interference:.15,interruption:false,dns_failure:false}
const simFields: [keyof Omit<SimConfig,'interruption'|'dns_failure'>,string,number,number,number][]=[
  ['seed','Random seed',0,4294967295,1],['clients','Clients',1,24,1],['access_points','Access points',1,6,1],
  ['seconds','Duration (s)',3,30,1],['bandwidth_mbps','Bandwidth (Mbps)',.1,500,.1],
  ['packet_rate','Packets/s per client',1,35,1],['distance_m','Distance (m)',1,200,1],
  ['path_loss_exponent','Path-loss exponent',1,5,.1],['reference_signal_dbm','Reference signal (dBm)',-80,-20,1],
  ['access_point_capacity','Queue capacity',1,60,1],['loss','Packet loss probability',0,.95,.01],
  ['delay_ms','Propagation delay (ms)',0,1000,1],['jitter_ms','Jitter (ms)',0,500,1],['interference','Interference',0,.9,.01],
]
export function Simulator(){
  const job = useJob()
  const [config,setConfig]=useState<SimConfig>(initialSim)
  const [result,setResult]=useState<Simulation>()
  const [activeAp,setActiveAp]=useState(0)
  const tools = useData<Capabilities>('/system/capabilities')
  const [reference, setReference] = useState<{tx_bytes:number;rx_bytes:number;goodput_mbps:number}>()
  async function runReference() {
    setBusy(true); setError('')
    try { setReference(await job.run('/simulations/ns3', config)) }
    catch (problem) { setError(String(problem)) }
    finally { setBusy(false) }
  }
  const sims=useData<Simulation[]>('/simulations')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  return <><Head title="Network Simulator" description="Compare network conditions using a seeded educational queue model." action={<Badge status="SIMULATED"/>}/><ErrorMessage message={error||sims.error}/>
  <div className="two-columns"><form className="panel padded" onSubmit={async e=>{e.preventDefault();setBusy(true);setError('');try{setResult(await job.run<Simulation>('/simulations',config));setActiveAp(0);void sims.refresh()}catch(e){setError(String(e))}finally{setBusy(false)}}}><h2>Scenario configuration</h2><div className="fields">{simFields.map(([key,label,min,max,step])=><label className="field" key={key}>{label}<input type="number" required min={min} max={max} step={step} value={Number.isNaN(config[key])?'':config[key]} onChange={e=>setConfig({...config,[key]:e.target.valueAsNumber})}/></label>)}</div><div className="check-list"><label><input type="checkbox" checked={config.interruption} onChange={e=>setConfig({...config,interruption:e.target.checked})}/> Simulate link interruption</label><label><input type="checkbox" checked={config.dns_failure} onChange={e=>setConfig({...config,dns_failure:e.target.checked})}/> Simulate DNS failure</label></div><button className="primary" disabled={busy}><Activity size={17}/>{busy?'Simulating…':'Run simulation'}</button>{job.canCancel && <button type="button" className="secondary" onClick={job.cancel}>Cancel simulation</button>}</form>
  <section className="panel padded"><h2>Scenario comparison</h2>{sims.data?.length?<label className="field">Saved scenario<select value={result?.id??''} onChange={e=>{const row=sims.data?.find(row=>row.id===e.target.value);setResult(row);setActiveAp(0)}}><option value="">Select a scenario</option>{sims.data.map(row=><option key={row.id} value={row.id}>{dateTime(row.timestamp)} · seed {row.configuration.seed}</option>)}</select></label>:null}
  {result?<><Table heads={['Metric','Normal','Degraded']}>{Object.entries(result.normal.metrics).filter(([,value])=>typeof value==='number'||value==null).map(([key,value])=><tr key={key}><td>{pretty(key)}</td><td>{format(value,3)}</td><td>{format(result.degraded.metrics[key],3)}</td></tr>)}</Table><p className="subtle">Degraded scenario recorded {result.degraded.received} deliveries, {result.degraded.dropped} drops, {result.degraded.in_flight} unfinished packets and {result.degraded.switches} AP switches.</p>{result.degraded.model && <p>Simulated model · {result.degraded.model.status === 'ready' ? result.degraded.model.flagged_seconds + ' of ' + result.degraded.model.scored_seconds + ' scored seconds flagged' : result.degraded.model.reason}</p>}{result.degraded.checks.map(check=><p className="inline" key={check.name}><Badge status={check.status}/>{check.name}</p>)}</>:<Empty>Run or select a saved scenario to compare measurements.</Empty>}</section></div>
  {!!result?.degraded.diagnostics?.length&&<section className="panel padded"><h2>Simulated findings</h2><Findings items={result.degraded.diagnostics}/></section>}
  {tools.data?.extensions?.ns3 && <section className="panel padded"><h2>ns-3 wireless reference</h2><p className="subtle">One 802.11a access point with the selected client count, distance, packet rate, duration and seed.</p><button className="secondary" disabled={busy} onClick={()=>void runReference()}>Run ns-3 reference</button>{reference && <p>{reference.rx_bytes} of {reference.tx_bytes} application bytes delivered · {format(reference.goodput_mbps,3)} Mbps</p>}</section>}
  {result&&<section className="panel padded"><h2>Virtual topology</h2><div className="inline topology">{Array.from({length:result.configuration.access_points},(_,i)=><button key={i} className={activeAp===i?'primary':'secondary'} onClick={()=>setActiveAp(i)}><Wifi size={17}/> AP {i+1}</button>)}</div><p className="subtle">Initial client association · AP {activeAp+1}</p><div className="inline">{Array.from({length:result.configuration.clients},(_,i)=>i).filter(i=>i%result.configuration.access_points===activeAp).map(i=><span className="pill" key={i}><Cpu size={14}/> Client {i+1}</span>)}</div></section>}
  {result&&<section className="panel padded"><h2>Simulated latency by second</h2><div className="chart"><ResponsiveContainer><AreaChart data={result.normal.series.map((row,i)=>({second:row.second,Normal:row.latency_ms,Degraded:result.degraded.series[i].latency_ms}))}><CartesianGrid vertical={false} stroke="#e5e0db"/><XAxis dataKey="second"/><YAxis unit=" ms"/><Tooltip/><Area dataKey="Normal" stroke="#B4182D" fill="#f8e1dc" isAnimationActive={false}/><Area dataKey="Degraded" stroke="#37415C" fill="#e1e4ec" isAnimationActive={false}/></AreaChart></ResponsiveContainer></div></section>}</>
}

export function Devices(){
  const tools = useData<Capabilities>('/system/capabilities')
  const [receipt, setReceipt] = useState('')
  async function publish() {
    setBusy(true); setError(''); setReceipt('')
    try { const result = await request<{devices:number;topic:string}>('/devices/publish', 'POST')
      setReceipt(result.devices + ' device heartbeats acknowledged on ' + result.topic) }
    catch (problem) { setError(String(problem)) }
    finally { setBusy(false) }
  }
  const current=useData<Device[]>('/devices')
  const [config,setConfig]=useState({count:4,ticks:16,telemetry_interval:3,seed:42,fault:'link'})
  const [devices,setDevices]=useState<Device[]>()
  const [active,setActive]=useState('')
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const rows=devices??current.data??[]
  const selected=rows.find(row=>row.device_id===active)??rows[0]
  return <><Head title="Virtual Devices" description="Inspect simulated IoT connectivity, telemetry and recovery." action={<Badge status="SIMULATED"/>}/><ErrorMessage message={error||current.error}/>
  <form className="panel padded" onSubmit={async e=>{e.preventDefault();setError('');setBusy(true);try{setDevices(await request('/devices','POST',config));setReceipt('');setActive('')}catch(e){setError(String(e))}finally{setBusy(false)}}}><h2>Device scenario</h2><div className="fields">{([['count','Device count',1,12],['ticks','Ticks',4,60],['telemetry_interval','Heartbeat interval',1,15],['seed','Random seed',0,4294967295]] as const).map(([key,label,min,max])=><label className="field" key={key}>{label}<input type="number" required min={min} max={max} value={Number.isNaN(config[key])?'':config[key]} onChange={e=>setConfig({...config,[key]:e.target.valueAsNumber})}/></label>)}<label className="field">Fault<select value={config.fault} onChange={e=>setConfig({...config,fault:e.target.value})}><option value="link">Link interruption</option><option value="resource">Resource pressure</option><option value="none">None</option></select></label></div><button className="primary" disabled={busy}>{busy?'Simulating…':'Simulate devices'}</button></form>
  <section className="panel padded"><h2>Device timeline</h2>{tools.data?.extensions?.mqtt && rows.length>0 && <button className="secondary" disabled={busy} onClick={()=>void publish()}>Publish simulated heartbeats</button>}{receipt && <p role="status">{receipt}</p>}{selected?<><div className="inline topology">{rows.map(row=><button className={row.device_id===selected.device_id?'primary':'secondary'} key={row.device_id} onClick={()=>setActive(row.device_id)}>{row.device_id}</button>)}</div><p>{selected.state} · Last heartbeat: {selected.heartbeat_tick??'Unavailable'}</p><Table heads={['Tick','State','Battery','Temperature','Fault']}>{selected.events.map(event=><tr key={event.tick}><td>{event.tick}</td><td>{event.state}</td><td>{event.battery_percent}%</td><td>{format(event.temperature_c)} °C</td><td>{event.fault??'—'}</td></tr>)}</Table></>:<Empty>Simulate a device scenario to see state transitions.</Empty>}</section></>
}

export function Assistant(){
  type Reply={answer:string;references:{id?:string;timestamp?:string;kind:string;visible_bss?:number}[];provider:string}
  const [messages,setMessages]=useState<{question:string;reply:Reply}[]>([])
  const [question,setQuestion]=useState('')
  const [provider,setProvider]=useState('offline')
  const [consent,setConsent]=useState(false)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  async function send(value:string){
    if(!value.trim()||busy||(provider==='gemini'&&!consent))return
    setBusy(true);setError('')
    try{const reply=await request<Reply>('/assistant/chat','POST',{question:value,provider,external_consent:consent});setMessages(rows=>[...rows,{question:value,reply}]);setQuestion('');setConsent(false)}
    catch(e){setError(String(e))}finally{setBusy(false)}
  }
  return <><Head title="NetSense Assistant" description="Ask about measurements, recent incidents or diagnostic test failures."/><ErrorMessage message={error}/>
  <section className="panel padded chat"><div className="panel-head"><h2>Troubleshooting</h2><label className="field compact">Provider<select value={provider} onChange={e=>{setProvider(e.target.value);setConsent(false)}}><option value="offline">Offline rules</option><option value="ollama">Local Ollama</option><option value="gemini">Gemini (external)</option></select></label></div>
  {provider==='gemini'&&<label className="inline subtle"><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/> Send the relevant metric and numeric value to Gemini for this question.</label>}
  {!messages.length&&<><Empty>Start with a question about your connection.</Empty><div className="inline suggestions">{['Why is my Wi-Fi slow?','Why is packet loss increasing?','What caused the latest test failure?'].map(item=><button type="button" className="secondary" key={item} disabled={busy||(provider==='gemini'&&!consent)} onClick={()=>void send(item)}>{item}</button>)}</div></>}
  <div aria-live="polite">{messages.map((item,i)=><article className="thread" key={i}><div className="question">{item.question}</div><div className="reply"><b>NetSense Assistant · {item.reply.provider}</b><p>{item.reply.answer}</p>{item.reply.references.map(ref=><small key={ref.id ?? ref.kind}>{ref.kind === 'wifi_channels' ? ref.visible_bss + ' visible access points' : ref.kind + ' ' + ref.id?.slice(0,8) + ' · ' + dateTime(ref.timestamp)}</small>)}</div></article>)}</div>
  <form className="question-form" onSubmit={e=>{e.preventDefault();void send(question)}}><input aria-label="Question" value={question} maxLength={500} onChange={e=>setQuestion(e.target.value)} placeholder="Ask about this network…"/><button className="primary" disabled={busy||!question.trim()||(provider==='gemini'&&!consent)}><Send size={16}/>{busy?'Sending…':'Send'}</button></form></section></>
}

export function Reports(){
  const reports=useData<{tests:Run[];incidents:Finding[];samples:number}>('/reports')
  return <><Head title="Reports" description="Review saved diagnostic runs and export their measurements." action={<button className="secondary" onClick={()=>void reports.refresh()}>Refresh</button>}/><ErrorMessage message={reports.error}/>
  <section className="panel padded"><h2>Test reports</h2><p className="subtle">{reports.data? `${reports.data.samples} recent live observations · ${reports.data.tests.length} recorded runs`:'Loading reports…'}</p>{reports.data?.tests.length?<Table heads={['Started','Status','Checks','Export']}>{reports.data.tests.map(row=><tr key={row.id}><td>{dateTime(row.started_at)}</td><td><Badge status={row.status}/></td><td>{row.results.length}/{row.checks.length}</td><td><Exports id={row.id}/></td></tr>)}</Table>:<Empty>Run a diagnostic suite to generate a report.</Empty>}</section>
  <section className="panel padded"><h2>Diagnostic summary</h2><Findings items={reports.data?.incidents??[]}/></section></>
}

const settingFields:[keyof Omit<Config,'interface'|'health_weights'>,string,number,number][]=[['interval_seconds','Monitoring interval (s)',2,300],['retention_days','Retention (days)',1,365],['latency_limit_ms','Latency limit (ms)',1,5000],['dns_limit_ms','DNS limit (ms)',1,5000],['baseline_samples','Minimum ML baseline samples',60,1000],['scheduled_minutes','Scheduled checks (minutes, 0 disables)',0,1440]]
export function Settings({capabilities}:{capabilities?:Capabilities}){
  const settings=useData<Config>('/settings')
  const interfaces=useData<{name:string;up:boolean|null}[]>('/network/interfaces')
  const [changes,setChanges]=useState<Partial<Config>>({})
  const [message,setMessage]=useState('')
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const current={...settings.data,...changes}
  const weights=current.health_weights
  const weightTotal=weights?Object.values(weights).reduce((sum,value)=>sum+value,0):0
  return <><Head title="Settings" description="Configure monitoring, thresholds and local diagnostic scheduling."/><ErrorMessage message={error||settings.error||interfaces.error}/>
  {settings.data?<form className="panel padded" onSubmit={async e=>{e.preventDefault();setBusy(true);setMessage('');setError('');try{await request('/settings','PATCH',changes);await settings.refresh();setChanges({});setMessage('Settings saved.')}catch(e){setError(String(e))}finally{setBusy(false)}}}><h2>Collection and retention</h2><div className="fields"><label className="field">Interface<select value={current.interface??''} onChange={e=>setChanges({...changes,interface:e.target.value||null})}><option value="">Automatic default route</option>{current.interface&&!interfaces.data?.some(row=>row.name===current.interface)&&<option value={current.interface}>{current.interface} (unavailable)</option>}{interfaces.data?.map(row=><option key={row.name} value={row.name}>{row.name} {row.up?'(up)':'(down)'}</option>)}</select></label>{settingFields.map(([key,label,min,max])=><label className="field" key={key}>{label}<input type="number" required min={min} max={max} value={Number.isNaN(current[key])?'':current[key]} onChange={e=>setChanges({...changes,[key]:e.target.valueAsNumber})}/></label>)}</div>
  {weights&&<><h2>Health index weights</h2><div className="fields">{(Object.keys(weights) as (keyof HealthWeights)[]).map(key=><label key={key} className="field">{pretty(key)} (%)<input required type="number" min={1} max={95} value={Number.isNaN(weights[key])?'':weights[key]} onChange={e=>setChanges({...changes,health_weights:{...weights,[key]:e.target.valueAsNumber}})}/></label>)}</div><p className="subtle">Total {Number.isFinite(weightTotal)?weightTotal:'—'}%. Weights must add up to 100%.</p></>}
  <div className="inline"><button className="primary" disabled={busy||!Object.keys(changes).length||weightTotal!==100}>Save settings</button><span role="status">{message}</span></div></form>:<div className="panel"><Empty>Loading configuration…</Empty></div>}
  <section className="panel padded"><h2>Capabilities and privacy</h2><p className="subtle">{capabilities?.platform??'Detecting platform'} · Authorized endpoint {capabilities?.authorized_service_configured?'configured':'unset'}. Set NETSENSE_TEST_URL in the backend process to enable endpoint checks.</p><div className="inline">{Object.entries(capabilities?.tools??{}).map(([tool,available])=><Badge key={tool} status={`${tool}: ${available?'available':'unavailable'}`}/>)}</div><p className="subtle">Samples are stored on this host. The offline assistant is the default. Choosing Ollama sends diagnostic context to the local Ollama service. Gemini sends an allowlisted metric and value externally after explicit consent.</p></section></>
}
