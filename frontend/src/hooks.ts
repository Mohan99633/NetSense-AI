import { useCallback, useEffect, useRef, useState } from 'react'
import { type Measurement, request, type Stream } from './api'

export function useData<T>(path:string) {
  const [data,setData] = useState<T>()
  const [error,setError] = useState('')
  const refresh = useCallback(async () => {
    try { setData(await request<T>(path)); setError('') }
    catch (problem) { setError(String(problem)) }
  },[path])
  useEffect(() => { void refresh() }, [refresh])
  return {data,error,refresh}
}

export function mergeHistory(history:Measurement[], update:Measurement[]) {
  return [...new Map([...history,...update].map(row=>[row.id,row])).values()]
    .sort((a,b)=>a.timestamp.localeCompare(b.timestamp)).slice(-1500)
}

export function useMeasurements() {
  const [rows,setRows] = useState<Measurement[]>([])
  const [connection,setConnection] = useState('Connecting')
  const [monitor,setMonitor] = useState('Starting')
  useEffect(()=>{
    let stopped = false, socket:WebSocket, timer:number, delay = 500
    const accept = (data:Stream) => {
      if (stopped) return
      if (data.measurement) setRows(rows=>mergeHistory(rows,[data.measurement!]))
      setMonitor(data.monitor)
    }
    const connect = () => {
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/v1/metrics`)
      socket.onopen = () => { if (!stopped) { setConnection('Connected'); delay=500 } }
      socket.onmessage = event => { try { accept(JSON.parse(event.data)) } catch { setMonitor('Invalid stream message') } }
      socket.onerror = () => socket.close()
      socket.onclose = () => {
        if (stopped) return
        setConnection('Reconnecting')
        timer=window.setTimeout(connect,delay)
        delay=Math.min(delay*2,15000)
      }
    }
    void request<Measurement[]>('/network/history?limit=1500').then(history=>{
      if (!stopped) setRows(rows=>mergeHistory(history,rows))
    }).catch(()=>{})
    void request<Stream>('/network/metrics').then(accept).catch(()=>{})
    connect()
    return ()=>{stopped=true;window.clearTimeout(timer);socket.close()}
  },[])
  return {rows,connection,monitor}
}

type Job<T> = {id: string; status: 'RUNNING' | 'PASS' | 'CANCELLED' | 'ERROR'; result: T; detail?: string}

export function useJob() {
  const [id, setId] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])

  async function run<T>(path: string, payload?: unknown): Promise<T> {
    const controller = new AbortController()
    active.current = controller
    let job = await request<Job<T>>(path + '?background=true', 'POST', payload)
    try {
      if (!controller.signal.aborted) setId(job.id)
      while (job.status === 'RUNNING') {
        if (controller.signal.aborted) {
          job = await request<Job<T>>('/jobs/' + job.id + '/cancel', 'POST')
          break
        }
        await new Promise(resolve => setTimeout(resolve, 300))
        job = await request<Job<T>>('/jobs/' + job.id)
      }
      if (job.status !== 'PASS') throw new Error(job.detail ?? 'Operation cancelled')
      return job.result
    } finally {
      active.current = null
      setId('')
    }
  }

  return {run, canCancel: Boolean(id), cancel: () => active.current?.abort()}
}
