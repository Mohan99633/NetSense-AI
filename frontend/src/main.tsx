import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity, ArrowDown, ArrowDownUp, ArrowRight, ArrowUp, BrainCircuit, ChevronRight, CircleHelp,
  ClipboardList, FlaskConical, Cable, History, ListChecks, LayoutDashboard, Menu, Radio, Settings2, ShieldCheck,
  Signal, Terminal, Wifi, Workflow, X, Zap,
} from 'lucide-react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { dateTime, format, pretty, time, type Capabilities, type Measurement } from './api'
import { useData, useMeasurements } from './hooks'
import { Analyzer, Assistant, Devices, Diagnostics, Reports, Settings, Simulator, Testing } from './pages'
import { Guided, HardwareReadiness, IncidentReplay } from './workflows'
import './style.css'

const navigation = [
  {label:'Overview', icon:LayoutDashboard, group:'MONITOR'},
  {label:'Wi-Fi Analyzer', icon:Radio, group:'MONITOR'},
  {label:'Incident Replay', icon:History, group:'MONITOR'},
  {label:'Guided Troubleshooting', icon:ListChecks, group:'TOOLS'},
  {label:'Network Testing', icon:FlaskConical, group:'TOOLS'},
  {label:'AI Diagnostics', icon:BrainCircuit, group:'TOOLS'},
  {label:'Network Simulator', icon:Workflow, group:'TOOLS'},
  {label:'Virtual Devices', icon:Terminal, group:'TOOLS'},
  {label:'AI Assistant', icon:CircleHelp, group:'TOOLS'},
  {label:'Reports', icon:ClipboardList, group:'SYSTEM'},
  {label:'Settings', icon:Settings2, group:'SYSTEM'},
] as const
type Page = typeof navigation[number]['label']

function App() {
  const [hash,setHash] = useState(() => location.hash)
  const [slug, search] = hash.slice(1).split('?')
  const page = navigation.find(item => item.label.toLowerCase().replaceAll(' ', '-') === slug)?.label ?? 'Overview'
  const reviewRecent = new URLSearchParams(search).get('range') === '15'
  const [menu,setMenu] = useState(false)
  const {rows,connection,monitor} = useMeasurements()
  const {data:capabilities} = useData<Capabilities>('/system/capabilities')
  const latest=rows.at(-1)
  useEffect(()=>{ const change=()=>{setHash(location.hash);setMenu(false)}; window.addEventListener('hashchange',change); return ()=>window.removeEventListener('hashchange',change) },[])
  function go(next:Page) {
    location.hash = next.toLowerCase().replaceAll(' ','-')
    setHash(location.hash)
    setMenu(false)
  }
  return <div className="app-shell">
    {menu && <button aria-label="Close navigation overlay" className="overlay" onClick={()=>setMenu(false)}/>}
    <aside className={`sidebar ${menu?'opened':''}`}>
      <a className="brand" href="#overview" onClick={()=>go('Overview')}><span className="brand-mark"><Activity size={22}/></span><span>NetSense <strong>AI</strong></span></a>
      <nav aria-label="Main navigation">{['MONITOR','TOOLS','SYSTEM'].map(group=><div className="nav-group" key={group}><div className="nav-label">{group}</div>{navigation.filter(item=>item.group===group).map(item=><button key={item.label} aria-current={page===item.label?'page':undefined} onClick={()=>go(item.label)}><item.icon size={17}/>{item.label}{page===item.label && <ChevronRight className="nav-arrow" size={14}/>}</button>)}</div>)}</nav>
      <div className="sidebar-footer"><div className="side-node"><span className="node-icon"><ShieldCheck size={17}/></span><div><b>Local workspace</b><small>{capabilities?.platform ?? 'Detecting host'} · Private by default</small></div></div></div>
    </aside>
    <main>
      <header className="topbar"><div className="breadcrumb"><button className="menu-button icon-button" aria-label={menu?'Close navigation':'Open navigation'} onClick={()=>setMenu(!menu)}>{menu?<X size={20}/>:<Menu size={20}/>}</button><span>Workspace</span><ChevronRight size={14}/><b>{page}</b></div><div className="top-status"><span className={`pill ${connection==='Connected'?'ok':''}`}><i/>{connection==='Connected'?'Live stream':connection}</span></div></header>
      <div className="content">
        {page==='Overview' && <Overview latest={latest} rows={rows} monitor={monitor} go={go}/>}
        {page==='Guided Troubleshooting' && <Guided/>}
        {page==='Incident Replay' && <IncidentReplay key={reviewRecent ? 'recent' : 'manual'} autoLoadRecent={reviewRecent}/>}
        {page==='Wi-Fi Analyzer' && <Analyzer latest={latest}/>}
        {page==='Network Testing' && <Testing/>}
        {page==='AI Diagnostics' && <Diagnostics latest={latest}/>}
        {page==='Network Simulator' && <Simulator/>}
        {page==='Virtual Devices' && <Devices/>}
        {page==='AI Assistant' && <Assistant/>}
        {page==='Reports' && <Reports/>}
        {page==='Settings' && <Settings capabilities={capabilities}/>}
      </div>
    </main>
  </div>
}

function Overview({latest,rows,monitor,go}:{latest?:Measurement;rows:Measurement[];monitor:string;go:(page:Page)=>void}) {
  const [range,setRange] = useState(15)
  const [view,setView] = useState<'traffic'|'latency'>('traffic')
  const cutoff = Date.now()-range*60000
  const visible = rows.filter(row=>row.interface === latest?.interface && Date.parse(row.timestamp)>=cutoff)
  const chart = visible.map(row=>({...row,label:time(row.timestamp)}))
  const hasData = chart.some(row=>view==='traffic'?row.download_mbps!=null || row.upload_mbps!=null:row.latency_ms!=null)
  const score = latest?.health.score ?? null
  const cards = [
    {label:'Gateway latency', key:'latency_ms', value:latest?.latency_ms, unit:'ms', icon:Activity, note:'ICMP round-trip time'},
    {label:'Packet loss', key:'loss_percent', value:latest?.loss_percent, unit:'%', icon:ArrowDownUp, note:'Recent gateway probes'},
    {label:'Jitter', key:'jitter_ms', value:latest?.jitter_ms, unit:'ms', icon:Zap, note:'Variation in reply times'},
    {label:'Wi-Fi signal', key:'signal_dbm', value:latest?.signal_dbm, unit:'dBm', icon:Signal, note:'Connected access point'},
  ]
  return <>
    <div className="page-head"><div><h1>Network <em>Overview</em></h1></div><div className="inline overview-actions"><button className="secondary" onClick={()=>go('Network Testing')}><FlaskConical size={16}/> Run diagnostics</button><button className="primary" onClick={()=>go('Guided Troubleshooting')}>Troubleshoot <ArrowRight size={16}/></button></div></div>
    <section className="health-spread" aria-label="Network health and active interface">
      <div className="health-summary">
        <div className="contour-field" aria-hidden="true"/>
        <div className="health-body">
          <div className="signal-label"><Activity size={15}/> Network health index</div>
          <h2>{score !== null && <span className="score-reading">{score}<small>/100</small> </span>}{latest?.health.category ?? 'Waiting for samples'}</h2>
          <p>{score === null ? 'Latency, packet loss and link stability are required.' : 'Weighted score from available connection measurements.'}</p>
          {latest && <div className="health-coverage"><progress max={100} value={latest.health.coverage} aria-label="Measurement coverage"/><span>{latest.health.coverage}% coverage</span></div>}
        </div>
      </div>
      <div className="interface-summary">
        <div className="signal-label">{latest?.wifi.status === 'available' ? <Wifi size={15}/> : <Cable size={15}/>} Active interface</div>
        <div className="interface-state">
          <strong>{latest?.interface ?? 'Unavailable'}</strong>
          <span className="link-state"><i/>{latest?.connected === true ? 'Link up' : latest?.connected === false ? 'Link down' : 'Unknown'}</span>
        </div>
        <div className="interface-detail"><span>Default gateway</span><b>{latest?.gateway ?? 'Unavailable'}</b></div>
        {latest?.service && <div className="interface-detail"><span>Service</span><b title={dateTime(latest.service.observed_at)}>{latest.service.reachable ? `HTTP ${latest.service.http_status}` : 'No response'}</b></div>}
      </div>
    </section>
    <div className="section-label"><div><h2>Live measurements</h2><p>{latest?.historical?'Historical sample':monitor} {latest && <span>· Updated {time(latest.timestamp)}</span>}</p></div></div>
    <div className="metric-grid">{cards.map(card=><article className="metric-card" key={card.key} title={card.value==null?latest?.unavailable_reasons[card.key]:undefined}><div className="metric-symbol"><card.icon size={19}/></div><div className="metric-title">{card.label}</div><div className="metric-value">{format(card.value)} <small>{card.unit}</small></div><div className="metric-note"><span className={card.value!=null?'active':''}/>{card.value==null?'Unavailable':card.note}</div></article>)}</div>
    <div className="overview-bottom">
      <section className="panel chart-panel"><div className="panel-head"><div><h2>Network performance</h2><p>{latest?.interface ?? 'Selected interface'} · {range}-minute history</p></div><div className="segmented" aria-label="Time range">{[5,15,60].map(min=><button className={range===min?'selected':''} key={min} onClick={()=>setRange(min)}>{min}m</button>)}</div></div>
        <div className="chart-top"><div className="segmented" aria-label="Metric"><button className={view==='traffic'?'selected':''} onClick={()=>setView('traffic')}>Traffic</button><button className={view==='latency'?'selected':''} onClick={()=>setView('latency')}>Latency</button></div>{view==='traffic' && <div className="traffic-values"><span><ArrowDown size={13}/>{format(latest?.download_mbps,3)} Mbps</span><span><ArrowUp size={13}/>{format(latest?.upload_mbps,3)} Mbps</span></div>}</div>
        <div className="chart">{hasData ? <ResponsiveContainer width="100%" height="100%"><AreaChart data={chart} margin={{top:10,left:-12,bottom:0,right:12}}><defs><linearGradient id="chartFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="#B4182D" stopOpacity={.18}/><stop offset="100%" stopColor="#B4182D" stopOpacity={.01}/></linearGradient></defs><CartesianGrid vertical={false} stroke="#e5e0db" strokeDasharray="4 5"/><XAxis dataKey="label" tick={{fill:'#58647a',fontSize:11}} minTickGap={50} axisLine={false} tickLine={false}/><YAxis tick={{fill:'#58647a',fontSize:11}} domain={[0,'auto']} axisLine={false} tickLine={false}/><Tooltip contentStyle={{background:'#ffffff',border:'1px solid #dbe0f1',borderRadius:8}}/>{view==='traffic'?<><Area type="monotone" dataKey="download_mbps" name="Download (Mbps)" stroke="#B4182D" strokeWidth={2} fill="url(#chartFill)" isAnimationActive={false}/><Area type="monotone" dataKey="upload_mbps" name="Upload (Mbps)" stroke="#37415C" strokeWidth={2} fill="none" isAnimationActive={false}/></>:<Area type="monotone" dataKey="latency_ms" name="Latency (ms)" stroke="#B4182D" strokeWidth={2} fill="url(#chartFill)" isAnimationActive={false}/>}</AreaChart></ResponsiveContainer>:<div className="chart-empty"><Activity size={21}/><span>No {view} samples in this time range</span></div>}</div>
      </section>
      <section className="panel alerts"><div className="panel-head"><div><h2>Active diagnostics</h2><p>Findings from the latest sample</p></div><span className="counter">{latest?.diagnostics.length ?? 0}</span></div>
        {latest?.diagnostics.length ? latest.diagnostics.map(item=><div className="alert-row" key={item.code}><b>{item.title}</b><p>{item.action}</p></div>):<div className="alerts-empty"><div><ShieldCheck size={26}/></div><b>{latest?'No active findings':'Waiting for measurements'}</b><p>{latest?'No diagnostic rules triggered in the latest sample.':'The diagnostics engine needs a collected sample.'}</p></div>}
        <div className="inline">
          <button className="text-button" onClick={()=>go('AI Diagnostics')}>View diagnostics <ArrowRight size={15}/></button>
          <a className="text-button" href="#incident-replay?range=15"><History size={15}/> Review last 15 minutes</a>
        </div>
      </section>
    </div>
    <HardwareReadiness revision={latest?.id}/>
    {latest && Object.keys(latest.health.factors).length>0 && <section className="panel factors"><h2>Health score factors</h2><p>Sample recorded {dateTime(latest.timestamp)}</p><div>{Object.entries(latest.health.factors).map(([key,value])=><span key={key} className="pill">{pretty(key)} · {value.quality}% quality · {value.deduction} pt deduction</span>)}</div></section>}
  </>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App/></StrictMode>)
