/** 共同授权凭据与独家经营资格工作流接口封装。 */
import { request } from './client'

export type ActionResult = {
  ok: boolean
  message: string
  entry?: Record<string, any> | null
}

async function call<T = any>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error((data as ActionResult)?.message || `接口返回 ${response.status}`)
  }
  return data as T
}

function post(path: string, body: Record<string, unknown> = {}): Promise<ActionResult> {
  return call<ActionResult>(path, { method: 'POST', body: JSON.stringify(body) })
}

function get<T = any>(path: string): Promise<T> {
  return call<T>(path)
}

export type CredentialSlot = {
  权利人: string
  状态: string
  决定: string | null
  确认时间: string | null
  回执号: string | null
  同意记录id: string | null
}

export type Credential = {
  id: number
  凭据编号: string
  产权id: number
  产权登记号: string
  合作用途: string
  授权地区: string
  授权月份: string
  范围键: string
  版本: number
  状态: string
  完整授权: boolean
  共有权利人: string[]
  确认位: CredentialSlot[]
  同意记录: Record<string, any>[]
  绑定申请id: number | null
  绑定合作方: string | null
  消费申请id?: number | null
  锁定时间?: string | null
  消费时间?: string | null
}

export type ScopeCandidate = {
  申请id: number
  合作方: string
  申请状态: string
  受理时间: string | null
  独家流程状态: string | null
  独家资格状态: string | null
  待签去向: string | null
  凭据id: number | null
  凭据编号: string | null
  凭据状态: string | null
  完整授权: boolean
  已同意权利人: string[]
  未完成权利人: string[]
  已签成获资格: boolean
  排序: number | null
  查明结论: string
}

export type ScopeSummary = {
  合作用途: string
  授权地区: string
  授权月份: string
  范围键: string
  申请数: number
  完整授权待办数: number
  存在竞争: boolean
  本月资格方申请id: number | null
  资格查明依据: string | null
  本月资格方: ScopeCandidate | null
  候选申请: ScopeCandidate[]
  说明: string
}

export const authorizationApi = {
  listCredentials: (params: Record<string, string> = {}) => {
    const query = new URLSearchParams(params).toString()
    return get<{ items: Credential[]; total: number }>(`/api/authorization-credentials${query ? `?${query}` : ''}`)
  },
  getCredential: (id: number) => get<Credential>(`/api/authorization-credentials/${id}`),
  createCredential: (values: Record<string, unknown>) =>
    post('/api/authorization-credentials', { values }),
  confirm: (id: number, holder: string) =>
    post(`/api/authorization-credentials/${id}/confirm`, { 权利人: holder }),
  withdraw: (id: number, holder: string, reason = '') =>
    post(`/api/authorization-credentials/${id}/withdraw`, { 权利人: holder, 原因: reason }),
  lock: (id: number, applicationId: number) =>
    post(`/api/authorization-credentials/${id}/lock`, { 申请id: applicationId }),
  myDecisions: (holder: string) =>
    get<{ 权利人: string; total: number; decisions: Record<string, any>[] }>(
      `/api/my-authorizations?${new URLSearchParams({ 权利人: holder })}`,
    ),
  verifyWithdrawal: (consentId: string, conclusion: string, verifier: string) =>
    post(`/api/consents/${encodeURIComponent(consentId)}/verify-withdrawal`, {
      结论: conclusion, 核实人: verifier,
    }),
  eligibility: (scope: { 合作用途: string; 授权地区: string; 授权月份: string }) =>
    get<ScopeSummary>(`/api/exclusive-eligibility?${new URLSearchParams(scope)}`),
  conflicts: () => get<{ items: ScopeSummary[]; total: number }>('/api/exclusive-scopes/conflicts'),
  accept: (coopId: number, actor = '经办人') =>
    post(`/api/cooperation/${coopId}/accept`, { 经办人: actor }),
  credentialForApplication: (coopId: number) =>
    post(`/api/cooperation/${coopId}/authorization-credentials`, {}),
  sign: (coopId: number) => post(`/api/cooperation/${coopId}/sign`, {}),
  adjudicate: (coopId: number, decision: string) =>
    post(`/api/cooperation/${coopId}/adjudicate`, { 决定: decision }),
  reschedule: (coopId: number, month: string) =>
    post(`/api/cooperation/${coopId}/reschedule`, { 目标月份: month }),
  applicationView: (coopId: number) =>
    get<{ application: Record<string, any>; credential: Credential | null }>(
      `/api/cooperation/${coopId}/authorization`,
    ),
  salesPreparations: () =>
    get<{ items: Record<string, any>[]; total: number }>('/api/sales-preparations'),
  listRights: () => get<{ items: Record<string, any>[]; total: number }>('/api/rights?size=200'),
  listCooperations: () => get<{ items: Record<string, any>[]; total: number }>('/api/cooperation?size=200'),
  createRight: (values: Record<string, string>) => post('/api/rights', { values }),
  createCooperation: (values: Record<string, unknown>) => post('/api/cooperation', { values }),
}
