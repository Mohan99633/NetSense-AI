export type Status = 'RUNNING' | 'PASS' | 'FAIL' | 'WARNING' | 'ERROR' | 'SKIPPED' | 'UNSUPPORTED' | 'CANCELLED'
export type Wifi = {status: string; reason?: string; band?: string; ssid?: string; bssid?: string; channel?: number; frequency_mhz?: number; signal_dbm?: number; signal_percent?: number; security?: string; link_mbps?: number}
export type Finding = {code:string; title:string; severity:string; evidence:Record<string,unknown>; hypothesis:string; alternatives:string[]; action:string; verification:string; confidence:string; timestamp?:string}
export type Score = {score:number|null; coverage:number; category:string; factors: Record<string,{quality:number;weight:number;deduction:number}>}
export type Measurement = { id:string; timestamp:string; historical?:boolean; interface:string|null; connected:boolean|null; gateway:string|null; service?:{reachable:boolean;http_status?:number;response_ms?:number;observed_at:string}|null; wifi:Wifi; health:Score; model?:{score:number;anomaly:boolean;alert_active?:boolean;version:string}|null; diagnostics:Finding[]; unavailable_reasons:Record<string,string>; latency_ms:number|null; loss_percent:number|null; jitter_ms:number|null; signal_dbm:number|null; dns_ms:number|null; download_mbps:number|null; upload_mbps:number|null; stability_percent:number|null }
export type Stream = {measurement?:Measurement|null; monitor:string}
export type TestResult = {check:string; name:string; status:Status; target:string; result:Record<string, unknown>|null; explanation:string|null; recommendation:string|null; duration_ms:number|null}
export type Run = {current?:{result:{observed:number;planned:number;failures:number}};id:string; status:Status; started_at:string; duration_ms:number|null; checks:string[]; results:TestResult[]}
export type Test = {id:string; name:string; expected:string}
export type SimConfig = {seed:number;clients:number;access_points:number;seconds:number;bandwidth_mbps:number;packet_rate:number;distance_m:number;path_loss_exponent:number;reference_signal_dbm:number;access_point_capacity:number;loss:number;delay_ms:number;jitter_ms:number;interference:number;interruption:boolean;dns_failure:boolean}
export type Scenario = {model?:{status:string;scored_seconds?:number;flagged_seconds?:number;reason?:string}; diagnostics?:Finding[]; metrics:Record<string,number|null>; series:{second:number;latency_ms:number|null;packets:number}[]; sent:number; dropped:number; received:number; switches:number; in_flight:number; health:Score; checks:{name:string;status:Status}[]}
export type Simulation = {id:string;timestamp:string;configuration:SimConfig;normal:Scenario;degraded:Scenario}
export type Device = {device_id:string;state:string;heartbeat_tick:number|null;events:{tick:number;state:string;battery_percent:number;temperature_c?:number;fault?:string}[]}
export type HealthWeights = {latency_ms:number;loss_percent:number;stability_percent:number;dns_ms:number;signal_dbm:number;throughput_mbps:number}
export type Settings = {health_weights:HealthWeights;interval_seconds:number;retention_days:number;interface:string|null;latency_limit_ms:number;dns_limit_ms:number;baseline_samples:number;scheduled_minutes:number}
export type Capabilities = {extensions?:{ns3:boolean;mqtt:boolean};platform:string;tools:Record<string,boolean>;authorized_service_configured:boolean}

export async function request<T>(path:string, method = 'GET', data?:unknown, signal?:AbortSignal):Promise<T> {
  const response = await fetch('/api/v1' + path, {method, signal, ...(method === 'GET' ? {} : {
    headers:{'Content-Type':'application/json'}, body:JSON.stringify(data ?? {}),
  })})
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    throw new Error(typeof payload?.detail === 'string' ? payload.detail : `Request failed (${response.status})`)
  }
  return response.json()
}
export const dateTime = (input?:string) => input ? new Date(input).toLocaleString() : '—'
export const time = (input:string) => new Date(input).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})
export const format = (value?:number|null, places=1) => value == null ? '—' : value.toLocaleString(undefined,{maximumFractionDigits:places})
export const pretty = (value:string) => value.replaceAll('_', ' ')
