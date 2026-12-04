<template>
  <section class="page auth-page" data-testid="authorization-view">
    <header class="page-head">
      <div>
        <h2>共同授权凭据</h2>
        <p class="page-desc">
          一项产权的全部共有权利人针对同一合作用途逐一确认，同意记录持久可回查；
          合作签约前锁定并消费有效凭据，同月同地区独家资格只给签成的一家。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="auth-reload" @click="reloadAll">刷新</button>
        <button class="btn primary" type="button" data-testid="auth-demo" :disabled="busy" @click="loadDemo">
          {{ busy ? '演示进行中…' : '载入完整演示场景' }}
        </button>
      </div>
    </header>

    <p v-if="message" class="auth-message" :class="{ error: !!errorMessage }" data-testid="auth-message">
      {{ errorMessage || message }}
    </p>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">凭据总数</span><strong class="stat-value">{{ credentials.length }}</strong></article>
      <article class="stat-card"><span class="stat-label">完整有效</span><strong class="stat-value">{{ credentials.filter((c) => c.状态 === '有效').length }}</strong></article>
      <article class="stat-card"><span class="stat-label">已消费签约</span><strong class="stat-value">{{ credentials.filter((c) => c.状态 === '已消费').length }}</strong></article>
      <article class="stat-card"><span class="stat-label">竞争范围</span><strong class="stat-value">{{ conflicts.length }}</strong></article>
      <article class="stat-card"><span class="stat-label">销售准备</span><strong class="stat-value">{{ sales.length }}</strong></article>
    </div>

    <!-- 范围资格查明 -->
    <section class="auth-panel">
      <h3>经办人 · 本月独家资格查明</h3>
      <form class="analysis-form" @submit.prevent="queryEligibility">
        <label>合作用途
          <input v-model="scopeForm.合作用途" data-testid="scope-purpose" placeholder="如：苏绣联名丝巾独家销售" />
        </label>
        <label>授权地区
          <input v-model="scopeForm.授权地区" data-testid="scope-region" placeholder="如：江苏省苏州市" />
        </label>
        <label>授权月份
          <input v-model="scopeForm.授权月份" data-testid="scope-month" placeholder="YYYY-MM" />
        </label>
        <button class="btn primary" type="submit" data-testid="scope-query">查明资格方</button>
      </form>

      <div v-if="eligibility" class="eligibility" :data-testid="'eligibility-' + eligibility.范围键">
        <div class="winner-banner" :class="{ none: !eligibility.本月资格方 }">
          <template v-if="eligibility.本月资格方">
            <strong>本月资格方：{{ eligibility.本月资格方.合作方 }}</strong>
            <span class="muted">
              申请 #{{ eligibility.本月资格方.申请id }} ｜ 依据：{{ eligibility.资格查明依据 }} ｜
              {{ eligibility.本月资格方.查明结论 }}
            </span>
          </template>
          <template v-else><strong>该范围暂无完整授权的待办申请</strong></template>
        </div>
        <p class="scope-note">{{ eligibility.说明 }}</p>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>申请</th><th>合作方</th><th>受理时间</th><th>授权凭据</th><th>确认进度</th><th>流程状态</th><th>经办处置</th></tr>
            </thead>
            <tbody>
              <tr v-for="c in eligibility.候选申请" :key="c.申请id" :data-testid="`candidate-${c.申请id}`">
                <td>#{{ c.申请id }}</td>
                <td>{{ c.合作方 }}</td>
                <td>{{ c.受理时间 || '—' }}</td>
                <td>
                  <button class="link" type="button" @click="openCredential(c.凭据id ?? undefined)">
                    {{ c.凭据编号 || '未建凭据' }}
                  </button>
                  <span class="badge" :class="credBadgeClass(c.凭据状态)">{{ c.凭据状态 || '—' }}</span>
                </td>
                <td>
                  <span v-if="c.完整授权" class="ok-text">全部同意（{{ c.已同意权利人.join('、') }}）</span>
                  <span v-else class="warn-text">待确认：{{ c.未完成权利人.join('、') || '—' }}</span>
                </td>
                <td>{{ c.独家资格状态 || c.申请状态 }}</td>
                <td class="row-actions">
                  <button class="link" type="button" :data-testid="`award-${c.申请id}`" @click="adjudicate(c.申请id, '核定获胜')">核定获胜</button>
                  <button class="link" type="button" :data-testid="`wait-${c.申请id}`" @click="adjudicate(c.申请id, '继续等候')">继续等候</button>
                  <button class="link" type="button" :data-testid="`reschedule-${c.申请id}`" @click="reschedule(c.申请id)">重新约期</button>
                  <button class="link" type="button" :data-testid="`sign-${c.申请id}`" @click="signApplication(c.申请id)">签订签约</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- 新建凭据 -->
    <section class="auth-panel">
      <h3>发起共同授权凭据</h3>
      <form class="analysis-form" @submit.prevent="createCredential">
        <label>产权登记
          <select v-model.number="createForm.产权id" data-testid="cred-rights">
            <option :value="undefined" disabled>选择产权…</option>
            <option v-for="r in rights" :key="r.id" :value="r.id">
              #{{ r.id }} {{ r.登记编号 || r.登记号 }} ｜ {{ r.权利人 }}
            </option>
          </select>
        </label>
        <label>合作用途
          <input v-model="createForm.合作用途" data-testid="cred-purpose" placeholder="同一用途，不可与其他用途合并" />
        </label>
        <label>地区
          <input v-model="createForm.授权地区" data-testid="cred-region" placeholder="授权地区" />
        </label>
        <label>月份
          <input v-model="createForm.授权月份" data-testid="cred-month" placeholder="YYYY-MM" />
        </label>
        <button class="btn primary" type="submit" data-testid="cred-create">建立凭据</button>
      </form>
      <p class="muted small">凭据自动载入该产权登记上全部仍有资格的共有权利人；若该申请已有关联凭据，接口会幂等返回原凭据。</p>
    </section>

    <!-- 凭据列表 -->
    <section class="auth-panel">
      <h3>共同授权凭据台账（持久可回查）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>凭据编号</th><th>产权</th><th>用途 / 地区 / 月份</th><th>版本</th><th>状态</th><th>权利人确认</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="c in credentials" :key="c.id" :data-testid="`cred-row-${c.id}`">
              <td><button class="link" type="button" @click="openCredential(c.id)">{{ c.凭据编号 }}</button></td>
              <td>#{{ c.产权id }} {{ c.产权登记号 }}</td>
              <td>{{ c.合作用途 }}<br /><span class="muted small">{{ c.授权地区 }} · {{ c.授权月份 }}</span></td>
              <td>v{{ c.版本 }}</td>
              <td><span class="badge" :class="credBadgeClass(c.状态)">{{ c.状态 }}</span><span v-if="c.完整授权" class="ok-text small">完整</span></td>
              <td>
                <span v-for="s in c.确认位" :key="s.权利人" class="holder-chip" :class="slotClass(s.状态)">
                  {{ s.权利人 }}：{{ s.状态 }}
                </span>
              </td>
              <td class="row-actions">
                <button class="link" type="button" @click="openCredential(c.id)">详情/确认</button>
              </td>
            </tr>
            <tr v-if="!credentials.length"><td colspan="7" class="empty-state">暂无共同授权凭据，可先载入演示场景或手动发起</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 凭据详情 -->
    <div v-if="detail" class="modal-backdrop" data-testid="cred-detail-modal" @click.self="detail = null">
      <div class="modal wide">
        <h3>{{ detail.凭据编号 }} <span class="badge" :class="credBadgeClass(detail.状态)">{{ detail.状态 }}</span> （有效版本 v{{ detail.版本 }}）</h3>
        <p class="muted small">{{ detail.合作用途 }} ｜ {{ detail.授权地区 }} ｜ {{ detail.授权月份 }} ｜ 产权 #{{ detail.产权id }} {{ detail.产权登记号 }}</p>

        <h4>共有权利人确认位（本人操作，互不代签）</h4>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>权利人</th><th>状态</th><th>回执号</th><th>时间</th><th>本人操作</th></tr></thead>
            <tbody>
              <tr v-for="s in detail.确认位" :key="s.权利人" :data-testid="`slot-${detail.id}-${s.权利人}`">
                <td>{{ s.权利人 }}</td>
                <td><span class="badge" :class="slotClass(s.状态)">{{ s.状态 }}</span></td>
                <td>{{ s.回执号 || '—' }}</td>
                <td>{{ s.确认时间 || '—' }}</td>
                <td class="row-actions">
                  <button class="link" type="button" :data-testid="`confirm-${detail.id}-${s.权利人}`"
                    :disabled="s.状态 === '已同意'" @click="confirmHolder(detail.id, s.权利人)">
                    {{ s.状态 === '已同意' ? '已确认（重试幂等）' : '本人确认同意' }}
                  </button>
                  <button class="link danger" type="button" :data-testid="`withdraw-${detail.id}-${s.权利人}`"
                    :disabled="s.状态 !== '已同意'" @click="withdrawHolder(detail.id, s.权利人)">撤回同意</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <h4>同意记录台账</h4>
        <div class="ledger">
          <div v-for="e in detail.同意记录" :key="e.同意记录id" class="ledger-row" :data-testid="`ledger-${e.同意记录id}`">
            <span class="ledger-id">{{ e.同意记录id }}</span>
            <span>{{ e.权利人 }} · {{ e.决定 }}</span>
            <span class="badge" :class="consentBadgeClass(e.记录状态)">{{ e.记录状态 }}</span>
            <span class="muted small">{{ e.时间 }}</span>
            <span v-if="e.决定 === '撤回' && e.记录状态 === '撤回待核实'" class="row-actions">
              <button class="link" type="button" @click="verify(e.同意记录id, '确认撤回')">核实确认撤回</button>
              <button class="link" type="button" @click="verify(e.同意记录id, '驳回')">驳回</button>
            </span>
          </div>
          <p v-if="!detail.同意记录.length" class="muted small">尚无确认记录</p>
        </div>

        <div class="page-actions" style="margin-top: 12px">
          <button v-if="detail.绑定申请id" class="btn" type="button" @click="lockDetail">锁定给申请 #{{ detail.绑定申请id }}</button>
          <button class="btn primary" type="button" @click="detail = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- 本人决定回查 -->
    <section class="auth-panel">
      <h3>确认回执失联 · 本人决定回查</h3>
      <form class="analysis-form" @submit.prevent="queryMyDecisions">
        <label>权利人姓名
          <input v-model="myHolder" data-testid="my-holder" placeholder="输入本人姓名，仅返回本人决定与有效版本" />
        </label>
        <button class="btn primary" type="submit" data-testid="my-query">查询我的决定</button>
      </form>
      <div v-if="mine" data-testid="my-decisions">
        <p class="muted">共 {{ mine.total }} 条本人授权记录（不包含其他权利人的决定）</p>
        <div v-for="d in mine.decisions" :key="d.凭据id" class="my-card" :data-testid="`my-${d.凭据id}`">
          <div class="my-head">
            <strong>{{ d.凭据编号 }}</strong>
            <span class="badge" :class="credBadgeClass(d.凭据状态)">{{ d.凭据状态 }} · 有效版本 v{{ d.有效版本 }}</span>
          </div>
          <div class="muted small">{{ d.合作用途 }} ｜ {{ d.授权地区 }} ｜ {{ d.授权月份 }}</div>
          <div>本人决定：<span class="badge" :class="slotClass(d.本人决定.状态)">{{ d.本人决定.状态 }}</span>
            回执 {{ d.本人决定.回执号 || '—' }} ｜ {{ d.本人决定.确认时间 || '' }}
          </div>
        </div>
        <p v-if="mine.total === 0" class="empty-state">该权利人暂无授权决定记录</p>
      </div>
    </section>

    <!-- 独家合作申请与销售准备 -->
    <section class="auth-panel">
      <h3>独家合作申请与销售准备</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>ID</th><th>合作方</th><th>范围</th><th>状态</th><th>独家流程</th><th>凭据</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="a in exclusiveApps" :key="a.id" :data-testid="`app-row-${a.id}`">
              <td>#{{ a.id }}</td>
              <td>{{ a.合作方 }}</td>
              <td>{{ a.合作用途 }}<br /><span class="muted small">{{ a.授权地区 }} · {{ a.授权月份 }}</span></td>
              <td>{{ a.status }}</td>
              <td>{{ a.独家资格状态 || '—' }}<br /><span class="muted small">{{ a.独家流程状态 || '' }}</span></td>
              <td>#{{ a.授权凭据id || '—' }}</td>
              <td class="row-actions">
                <button class="link" type="button" @click="acceptApp(a.id)">受理</button>
                <button class="link" type="button" @click="makeCredential(a.id)">建凭据</button>
                <button class="link" type="button" @click="openCredential(a.授权凭据id)">凭据</button>
                <button class="link" type="button" @click="signApplication(a.id)">签订</button>
                <button class="link" type="button" @click="showDestination(a.id)">去向</button>
              </td>
            </tr>
            <tr v-if="!exclusiveApps.length"><td colspan="7" class="empty-state">暂无独家合作申请</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="auth-panel">
      <h3>销售准备台账（签成获准方自动建档）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>编号</th><th>合作方</th><th>范围</th><th>凭据</th><th>状态</th><th>进入时间</th></tr></thead>
          <tbody>
            <tr v-for="s in sales" :key="s.id">
              <td>{{ s.销售准备编号 }}</td>
              <td>{{ s.合作方 }}</td>
              <td>{{ s.合作用途 }} · {{ s.授权地区 }} · {{ s.授权月份 }}</td>
              <td>{{ s.凭据编号 }}</td>
              <td><span class="badge ok">{{ s.状态 }}</span></td>
              <td>{{ s.进入时间 }}</td>
            </tr>
            <tr v-if="!sales.length"><td colspan="6" class="empty-state">尚无签成的独家资格，销售准备未启动</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <footer class="page-foot">
      <span>共同授权凭据与同意记录持久保存在后端数据库，可随时按凭据或本人回查</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { authorizationApi, type Credential, type ScopeSummary } from '@/api/authorization-api'
import { createEntry } from '@/api/backend-service'

const credentials = ref<Credential[]>([])
const rights = ref<Record<string, any>[]>([])
const cooperations = ref<Record<string, any>[]>([])
const sales = ref<Record<string, any>[]>([])
const conflicts = ref<ScopeSummary[]>([])
const eligibility = ref<ScopeSummary | null>(null)
const detail = ref<Credential | null>(null)
const mine = ref<{ total: number; decisions: Record<string, any>[] } | null>(null)
const message = ref('')
const errorMessage = ref('')
const busy = ref(false)

const scopeForm = ref({ 合作用途: '', 授权地区: '', 授权月份: '' })
const createForm = ref<{ 产权id: number | undefined; 合作用途: string; 授权地区: string; 授权月份: string }>({
  产权id: undefined, 合作用途: '', 授权地区: '', 授权月份: '',
})
const myHolder = ref('')

const exclusiveApps = computed(() =>
  cooperations.value.filter((a) => String(a['是否独家'] || '') === '是' || (a['合作用途'] && a['授权地区'] && a['授权月份'])),
)

function setMessage(text: string, isError = false) {
  message.value = text
  errorMessage.value = isError ? text : ''
}

async function run(action: () => Promise<{ ok: boolean; message: string }>, success?: string) {
  errorMessage.value = ''
  try {
    const result = await action()
    if (!result.ok) {
      setMessage(result.message, true)
      return false
    }
    setMessage(success || result.message)
    await reloadAll()
    if (detail.value) await refreshDetail(detail.value.id)
    return true
  } catch (error) {
    setMessage(error instanceof Error ? error.message : '操作失败', true)
    return false
  }
}

async function reloadAll() {
  const [cred, rightList, coopList, salesList, conflictList] = await Promise.all([
    authorizationApi.listCredentials({ size: '200' }),
    authorizationApi.listRights(),
    authorizationApi.listCooperations(),
    authorizationApi.salesPreparations(),
    authorizationApi.conflicts(),
  ])
  credentials.value = cred.items
  rights.value = rightList.items
  cooperations.value = coopList.items
  sales.value = salesList.items
  conflicts.value = conflictList.items
}

async function refreshDetail(id: number) {
  detail.value = await authorizationApi.getCredential(id)
}

async function openCredential(id?: number | null) {
  if (!id) {
    setMessage('该申请还没有关联共同授权凭据', true)
    return
  }
  detail.value = await authorizationApi.getCredential(id)
}

async function queryEligibility() {
  if (!scopeForm.value.合作用途) {
    setMessage('请先填写合作用途', true)
    return
  }
  eligibility.value = await authorizationApi.eligibility({ ...scopeForm.value })
  setMessage(eligibility.value.说明)
}

async function createCredential() {
  if (!createForm.value.产权id) {
    setMessage('请选择产权登记', true)
    return
  }
  await run(
    () => authorizationApi.createCredential({ ...createForm.value }),
    '共同授权凭据已建立，请在详情中通知各位权利人逐一确认',
  )
}

async function confirmHolder(id: number, holder: string) {
  await run(() => authorizationApi.confirm(id, holder))
}

async function withdrawHolder(id: number, holder: string) {
  const reason = window.prompt(`请填写「${holder}」撤回同意的原因（可留空）：`, '本人申请撤回') ?? ''
  await run(() => authorizationApi.withdraw(id, holder, reason))
}

async function verify(consentId: string, conclusion: string) {
  const verifier = window.prompt('请输入核实经办人姓名：', '经办人周衡') ?? '经办人'
  await run(() => authorizationApi.verifyWithdrawal(consentId, conclusion, verifier))
}

async function lockDetail() {
  const current = detail.value
  if (!current?.绑定申请id) return
  const credentialId = current.id
  const applicationId = Number(current.绑定申请id)
  await run(() => authorizationApi.lock(credentialId, applicationId))
}

async function queryMyDecisions() {
  if (!myHolder.value.trim()) {
    setMessage('请输入权利人姓名', true)
    return
  }
  mine.value = await authorizationApi.myDecisions(myHolder.value.trim())
  setMessage(`已返回「${myHolder.value.trim()}」本人的 ${mine.value.total} 条授权决定`)
}

async function acceptApp(id: number) {
  await run(() => authorizationApi.accept(id))
}

async function makeCredential(id: number) {
  const ok = await run(() => authorizationApi.credentialForApplication(id))
  if (ok) await openCredential(credentials.value.find((c) => c.绑定申请id === id)?.id)
}

async function signApplication(id: number) {
  const ok = await run(() => authorizationApi.sign(id))
  if (ok && scopeForm.value.合作用途) await queryEligibility()
}

async function adjudicate(id: number, decision: string) {
  await run(() => authorizationApi.adjudicate(id, decision))
  if (eligibility.value) await queryEligibility()
}

async function reschedule(id: number) {
  const month = window.prompt('请输入重新约期的目标月份（YYYY-MM）：', '2026-10')
  if (!month) return
  await run(() => authorizationApi.reschedule(id, month))
}

async function showDestination(id: number) {
  const view = await authorizationApi.applicationView(id)
  const app = view.application
  setMessage(`申请 #${id} 去向：${app['待签去向'] || app['独家资格状态'] || app.status}`)
}

function credBadgeClass(status: string | null | undefined) {
  if (status === '有效' || status === '已锁定' || status === '已消费') return 'ok'
  if (status === '已失效') return 'bad'
  return 'pending'
}

function slotClass(status: string) {
  if (status === '已同意') return 'ok'
  if (status === '已撤回') return 'bad'
  if (status === '撤回待核实') return 'warn'
  return 'pending'
}

function consentBadgeClass(status: string) {
  if (status === '有效' || status === '撤回已驳回') return 'ok'
  if (status === '撤回已核实') return 'bad'
  return 'warn'
}

async function loadDemo() {
  busy.value = true
  errorMessage.value = ''
  try {
    const stamp = Date.now()
    const scope = { 合作用途: `演示用途-苏绣联名${stamp % 100000}`, 授权地区: '江苏省苏州市', 授权月份: '2026-09' }
    scopeForm.value = { ...scope }
    const rightsRes = await createEntry('rights', {
      权利类型: '刺绣外观设计专利', 登记号: `DEMO-PAT-${stamp}`, 登记编号: `RIGH-DEMO-${stamp}`,
      权利人: '沈墨、苏青', 保护期限: '10年',
    })
    if (!rightsRes.ok) throw new Error(rightsRes.message)
    const rid = rightsRes.entry?.id as number

    async function makeApp(team: string, at: string, no: string) {
      const res = await createEntry('cooperation', {
        合作方: team, 合作内容: scope.合作用途, 签署日期: '2026-09-10', 登记编号: no,
        产权id: String(rid), 是否独家: '是', ...scope, 受理时间: at,
      })
      if (!res.ok) throw new Error(res.message)
      const id = res.entry?.id as number
      await authorizationApi.accept(id)
      const credRes = await authorizationApi.credentialForApplication(id)
      if (!credRes.ok) throw new Error(credRes.message)
      const cid = credRes.entry?.id as number
      for (const holder of ['沈墨', '苏青']) {
        const cr = await authorizationApi.confirm(cid, holder)
        if (!cr.ok) throw new Error(cr.message)
      }
      return { id, cid }
    }

    const a = await makeApp('锦绣江南演示团队', '2026-09-01T09:00:00', `COOP-DEMO-A-${stamp}`)
    const b = await makeApp('吴中织造演示团队', '2026-09-01T09:30:00', `COOP-DEMO-B-${stamp}`)
    await authorizationApi.adjudicate(a.id, '核定获胜')
    const signRes = await authorizationApi.sign(a.id)
    if (!signRes.ok) throw new Error(signRes.message)
    await reloadAll()
    await queryEligibility()
    mine.value = await authorizationApi.myDecisions('沈墨')
    setMessage(`演示场景已完成：团队A（申请 #${a.id}／凭据 #${a.cid}）签成并进入销售准备；团队B（申请 #${b.id}／凭据 #${b.cid}）转继续等候。`)
  } catch (error) {
    setMessage(error instanceof Error ? error.message : '演示场景失败', true)
  } finally {
    busy.value = false
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.auth-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  margin: 14px 0;
}
.auth-panel h3 { margin: 0 0 10px; font-size: 17px; }
.auth-panel h4 { margin: 16px 0 8px; font-size: 14px; color: #344e40; }
.auth-message { padding: 10px 14px; border-radius: 8px; background: #e6ede7; color: #163e32; font-size: 13px; }
.auth-message.error { background: #fdecea; color: #b42318; }
.muted { color: var(--muted); }
.small { font-size: 12px; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; margin-left: 6px; white-space: nowrap; }
.badge.ok { background: #e7f6ec; color: #176c3a; }
.badge.bad { background: #fdecea; color: #b42318; }
.badge.warn { background: #fff4e0; color: #9a5b06; }
.badge.pending { background: #eef2f0; color: #50665e; }
.ok-text { color: #176c3a; font-size: 12px; }
.warn-text { color: #9a5b06; font-size: 12px; }
.link.danger { color: #b42318; }
.holder-chip { display: inline-block; margin: 2px 4px 2px 0; padding: 2px 8px; border-radius: 6px; font-size: 12px; background: #f1f5f3; }
.holder-chip.ok { background: #e7f6ec; color: #176c3a; }
.holder-chip.bad { background: #fdecea; color: #b42318; }
.holder-chip.warn { background: #fff4e0; color: #9a5b06; }
.winner-banner { display: flex; flex-direction: column; gap: 4px; padding: 12px 14px; border-radius: 8px; background: #e7f6ec; border: 1px solid #bfe3cc; margin-bottom: 8px; }
.winner-banner.none { background: #f1f5f3; border-color: var(--border); }
.scope-note { font-size: 13px; color: #344e40; margin: 6px 0 10px; }
.modal.wide { width: min(980px, 100%); }
.ledger { display: flex; flex-direction: column; gap: 6px; }
.ledger-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; padding: 8px 10px; background: #fafbfc; border: 1px solid var(--border); border-radius: 8px; font-size: 13px; }
.ledger-id { font-family: monospace; font-size: 12px; color: var(--muted); }
.my-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin: 8px 0; display: flex; flex-direction: column; gap: 4px; background: #fafbfc; }
.my-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.analysis-form select, .analysis-form input { min-width: 160px; }
</style>
