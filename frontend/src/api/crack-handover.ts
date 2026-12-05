/** 裂缝桩号-方向检索与选段领办交接的接口封装。 */
import { request } from './client'
import type { EntryRow, PageResult } from '@/data/types'

export type RangeSnapshot = {
  start_m: number
  end_m: number
  start_label: string
  end_label: string
  length_m?: number
  label?: string
}

export type SegmentHit = {
  segment_id: number
  路段编号: string
  起点桩号: string
  终点桩号: string
  segment_range: RangeSnapshot
  overlap: RangeSnapshot
  overlap_length_m: number
}

export type SearchHit = EntryRow & {
  span: RangeSnapshot | null
  query_match: RangeSnapshot | null
  segment_hits: SegmentHit[]
}

export type SearchResult = {
  items: SearchHit[]
  total: number
  page: number
  size: number
  query: Record<string, unknown>
  ok?: boolean
  message?: string
}

export type Claim = {
  id: number
  no: string
  crack_id: number
  crack_no: string
  segment_id: number
  segment_no: string
  direction?: string | null
  claimant?: string
  qualified: boolean
  capable: boolean
  overlap: RangeSnapshot
  search_coordinates: Record<string, unknown>
  status: string
  batch_id: number | null
  resolved_role?: string
  created_at: string
}

export type Batch = {
  id: number
  no: string
  crack_id: number
  crack_no: string
  claim_ids: number[]
  claim_nos: string[]
  segment_nos: string[]
  status: string
  created_at: string
  processed_at: string | null
  credential_id: number | null
  claims?: Claim[]
  credential?: Credential | null
}

export type Party = {
  role: string
  basis_type: string
  basis: string
  claim_id: number
  claim_no: string
  segment_id: number
  segment_no: string
  claimant?: string
  scope: RangeSnapshot
  segment_range: RangeSnapshot
  search_coordinates: Record<string, unknown>
}

export type Selection = Party & {
  selection_id: string
  confirmed: boolean
  accepted: boolean | null
}

export type Credential = {
  id: number
  no: string
  status: string
  batch_id: number
  batch_no: string
  crack_id: number
  crack_no: string
  rule_code: string
  rule_name: string
  rule_detail: string
  lead: Party
  co_organizers: Party[]
  selections: Selection[]
  original_search_coordinates: Record<string, unknown>
  all_search_coordinates: Record<string, unknown>[]
  receipt_id: number | null
  issued_at: string
  received_at: string | null
  receiver: string | null
}

export type ReceiptItem = {
  selection_id: string
  claim_id: number
  claim_no: string
  segment_id: number
  segment_no: string
  role: string
  adopted_scope: RangeSnapshot
  segment_range_snapshot: RangeSnapshot
}

export type Receipt = {
  id: number
  no: string
  status: string
  credential_id: number
  credential_no: string
  batch_id: number
  crack_id: number
  crack_no: string
  receiver: string
  received_at: string
  items: ReceiptItem[]
  snapshot_note: string
}

export type HandoverGroup = {
  segment_id: number
  segment_no: string
  role: string
  scope: RangeSnapshot
  basis: string
  claim_no: string | null
  credential_no: string | null
  received: boolean
  receipt_no: string | null
}

export type HandoverRow = {
  crack_id: number
  id: number
  裂缝编号: string
  裂缝类型: string
  行车方向: string
  span: RangeSnapshot | null
  handover_status: string
  groups: HandoverGroup[]
  claim_count: number
  batch: Batch | null
  credential: Credential | null
  receipt: Receipt | null
  lead_scope: RangeSnapshot | null
  co_organizers: Party[]
  original_search_coordinates: Record<string, unknown> | null
}

type OkResult<T> = { ok: boolean; message: string; entry?: T; items?: T[]; total?: number }

async function jsonOrThrow<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

function queryString(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && String(value).trim() !== '') {
      search.set(key, String(value))
    }
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export function listSegments(): Promise<PageResult> {
  return jsonOrThrow<PageResult>('/api/segment?size=200&page=1')
}

export function listCrackIdentities(): Promise<PageResult> {
  return jsonOrThrow<PageResult>('/api/crack?size=200&page=1')
}

export function searchCracks(params: {
  segment_id?: number | string | null
  direction?: string | null
  station?: string | null
  station_from?: string | null
  station_to?: string | null
  keyword?: string | null
}): Promise<SearchResult> {
  return jsonOrThrow<SearchResult>(`/api/crack/segment-search${queryString(params)}`)
}

export function registerCrack(values: Record<string, string>): Promise<OkResult<EntryRow>> {
  return jsonOrThrow<OkResult<EntryRow>>('/api/crack/register', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
}

export function loadDemoScenario(): Promise<{
  ok: boolean
  message: string
  segments: EntryRow[]
  cracks: EntryRow[]
}> {
  return jsonOrThrow('/api/crack/demo-scenario', { method: 'POST', body: '{}' })
}

export function createClaim(
  crackId: number,
  data: Record<string, unknown>,
): Promise<OkResult<Claim>> {
  return jsonOrThrow<OkResult<Claim>>(`/api/crack/${crackId}/claims`, {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export function listClaims(): Promise<{ ok: boolean; items: Claim[] }> {
  return jsonOrThrow(`/api/crack/claims`)
}

export function createBatch(claimIds: number[], note = ''): Promise<OkResult<Batch>> {
  return jsonOrThrow<OkResult<Batch>>('/api/crack/batches', {
    method: 'POST',
    body: JSON.stringify({ claim_ids: claimIds, note }),
  })
}

export function listBatches(): Promise<{ ok: boolean; items: Batch[] }> {
  return jsonOrThrow('/api/crack/batches')
}

export function processBatch(batchId: number): Promise<OkResult<Credential>> {
  return jsonOrThrow<OkResult<Credential>>(`/api/crack/batches/${batchId}/process`, {
    method: 'POST',
    body: '{}',
  })
}

export function listCredentials(): Promise<{ ok: boolean; items: Credential[] }> {
  return jsonOrThrow('/api/crack/credentials')
}

export function receiveCredential(
  credentialId: number,
  receiver: string,
): Promise<OkResult<Receipt>> {
  return jsonOrThrow<OkResult<Receipt>>(
    `/api/crack/credentials/${credentialId}/receive`,
    { method: 'POST', body: JSON.stringify({ receiver }) },
  )
}

export function listReceipts(): Promise<{ ok: boolean; items: Receipt[] }> {
  return jsonOrThrow('/api/crack/receipts')
}

export function handoverList(params: {
  segment_id?: number | string | null
  direction?: string | null
  status?: string | null
}): Promise<{ items: HandoverRow[]; total: number }> {
  return jsonOrThrow(`/api/crack/handover-list${queryString({ size: 200, ...params })}`)
}

export function getCrackDetail(crackId: number): Promise<{ ok: boolean; entry: EntryRow & { handover: unknown } }> {
  return jsonOrThrow(`/api/crack/${crackId}`)
}

export function adjustSegmentBoundary(
  segmentId: number,
  data: { 起点桩号: string; 终点桩号: string; reason?: string },
): Promise<OkResult<EntryRow>> {
  return jsonOrThrow<OkResult<EntryRow>>(`/api/segment/${segmentId}/boundary`, {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export function receiveSegmentAttribution(
  segmentId: number,
  receiver: string,
): Promise<OkResult<EntryRow>> {
  return jsonOrThrow<OkResult<EntryRow>>(
    `/api/segment/${segmentId}/receive-attribution`,
    { method: 'POST', body: JSON.stringify({ receiver }) },
  )
}
