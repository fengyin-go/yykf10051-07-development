<template>
  <section class="page crack-handover" data-module="crack">
    <header class="page-head">
      <div>
        <h2>裂缝记录 · 桩号方向检索与领办交接</h2>
        <p class="page-desc">
          按实际路段、桩号与行车方向联合检索裂缝清单；跨 K21+000 分界的裂缝始终保持同一个裂缝身份，
          选段领办同批调度后按桩号规则产生唯一主办凭据，受理人按凭据确认接收。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="crack-demo" type="button" :disabled="busy === 'demo'" @click="doDemo">
          载入演示场景（K20+990 / K21+000）
        </button>
        <button class="btn" data-testid="crack-reload" type="button" @click="reloadAll">刷新</button>
        <button class="btn primary" data-testid="crack-open-create" type="button" @click="openCreate">
          登记裂缝
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text banner" role="alert" data-testid="crack-error">{{ errorMessage }}</p>
    <p v-if="notice" class="notice-text banner" role="status" data-testid="crack-notice">{{ notice }}</p>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">裂缝身份总数</span><strong class="stat-value">{{ identityTotal }}</strong></article>
      <article class="stat-card"><span class="stat-label">跨路段命中裂缝</span><strong class="stat-value">{{ crossCount }}</strong></article>
      <article class="stat-card"><span class="stat-label">已签发主办凭据</span><strong class="stat-value">{{ credentials.length }}</strong></article>
      <article class="stat-card"><span class="stat-label">已生效接收记录</span><strong class="stat-value">{{ receipts.length }}</strong></article>
    </div>

    <!-- 1. 桩号 + 方向 + 路段联合检索 -->
    <section class="panel" data-testid="search-panel">
      <h3>① 从实际路段检索裂缝清单</h3>
      <form class="filter-bar" @submit.prevent="runSearch">
        <label class="filter-item">
          <span>实际路段</span>
          <select v-model="filters.segmentId" data-testid="crack-filter-segment">
            <option value="">全部路段（按桩号检索）</option>
            <option v-for="seg in segments" :key="seg.id" :value="seg.id">
              {{ seg['路段编号'] }}（{{ seg['起点桩号'] }}～{{ seg['终点桩号'] }}）
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>行车方向</span>
          <select v-model="filters.direction" data-testid="crack-filter-direction">
            <option value="">全部方向</option>
            <option value="东行">东行</option>
            <option value="西行">西行</option>
          </select>
        </label>
        <label class="filter-item">
          <span>桩号（点）</span>
          <input v-model="filters.station" data-testid="crack-filter-station" placeholder="如 K20+990" />
        </label>
        <label class="filter-item">
          <span>桩号起</span>
          <input v-model="filters.stationFrom" data-testid="crack-filter-from" placeholder="K20+000" />
        </label>
        <label class="filter-item">
          <span>桩号止</span>
          <input v-model="filters.stationTo" data-testid="crack-filter-to" placeholder="K21+000" />
        </label>
        <label class="filter-item">
          <span>领办班组/受理人</span>
          <input v-model="claimantName" data-testid="crack-claimant" placeholder="用于选段领办署名" />
        </label>
        <button class="btn primary" data-testid="crack-search-query" type="submit">查询</button>
        <button class="btn ghost" data-testid="crack-search-reset" type="button" @click="resetFilters">重置条件</button>
      </form>

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>裂缝编号（原身份）</th>
              <th>类型</th>
              <th>方向</th>
              <th>桩号范围</th>
              <th>各路段命中与重叠范围（同一身份）</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in results" :key="row.id" :data-testid="`crack-row-${row.id}`" :data-crack-no="row['裂缝编号']">
              <td><strong>{{ row['裂缝编号'] }}</strong><br /><span class="muted">id={{ row.id }}</span></td>
              <td>{{ row['裂缝类型'] ?? '—' }}</td>
              <td><span class="dir-tag" :class="row['行车方向'] === '西行' ? 'west' : 'east'">{{ row['行车方向'] ?? '未登记' }}</span></td>
              <td>{{ rangeLabel(row.span) }}</td>
              <td>
                <div v-if="row.segment_hits?.length" class="hit-list">
                  <div v-for="hit in row.segment_hits" :key="hit.segment_id" class="hit-chip" :data-testid="`hit-${row.id}-${hit.segment_id}`">
                    <span class="hit-seg">{{ hit.路段编号 }}</span>
                    <span class="hit-range">{{ hit.overlap.label }}（{{ hit.overlap_length_m }}m）</span>
                    <button
                      class="link claim-link"
                      type="button"
                      :data-testid="`claim-${row.id}-${hit.segment_id}`"
                      :disabled="busy === `claim-${row.id}-${hit.segment_id}`"
                      @click="claimFromHit(row, hit)"
                    >按此路段领办</button>
                  </div>
                </div>
                <span v-else class="muted">暂无路段桩号重叠</span>
              </td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`dossier-${row.id}`" @click="openDossier(row.id)">查看档案</button>
              </td>
            </tr>
            <tr v-if="!results.length">
              <td colspan="6" class="empty-state">当前条件下没有检索到裂缝，可先登记裂缝或载入演示场景。</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="page-foot"><span>检索命中 {{ searchTotal }} 条裂缝身份（跨段裂缝在多个路段下仍为同一行/同一 id）</span></p>
    </section>

    <!-- 2. 路段分界更正 -->
    <section class="panel" data-testid="boundary-panel">
      <h3>② 路段划分与 K21+000 分界更正</h3>
      <p class="muted small">更正分界后，裂缝按新分界重新检索；已生效接收记录自带桩号快照，不受改界影响。</p>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>路段编号</th><th>当前桩号范围</th><th>负责人</th><th>归段同步</th><th>更正为（起 / 止）</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="seg in segments" :key="seg.id" :data-testid="`boundary-row-${seg.id}`">
              <td>{{ seg['路段编号'] }}</td>
              <td>{{ seg['起点桩号'] }}～{{ seg['终点桩号'] }}</td>
              <td>{{ seg['负责人'] ?? '—' }}</td>
              <td class="small">
                <span v-if="seg['归段结果']" :title="String(seg['归段结果'])">{{ truncate(String(seg['归段结果']), 42) }}</span>
                <span v-else class="muted">—</span>
                <button
                  v-if="seg['归段结果'] && seg['归段接收状态'] !== '已接收'"
                  class="link"
                  type="button"
                  :data-testid="`seg-receive-attr-${seg.id}`"
                  @click="receiveSegmentAttr(seg)"
                >接收归段结果</button>
                <span v-else-if="seg['归段接收状态'] === '已接收'" class="ok-text">已接收（{{ seg['归段接收人'] }}）</span>
              </td>
              <td>
                <div class="boundary-inputs">
                  <input v-model="boundaryForm[seg.id as number].start" :data-testid="`boundary-start-${seg.id}`" placeholder="K20+000" />
                  <input v-model="boundaryForm[seg.id as number].end" :data-testid="`boundary-end-${seg.id}`" placeholder="K21+000" />
                  <input v-model="boundaryForm[seg.id as number].reason" class="reason-input" placeholder="更正原因" />
                </div>
              </td>
              <td>
                <button class="btn" type="button" :data-testid="`boundary-submit-${seg.id}`"
                  :disabled="busy === `boundary-${seg.id}`" @click="submitBoundary(seg)">更正分界</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 3. 待入批领办 + 调度批次 + 主办凭据 -->
    <section class="panel" data-testid="dispatch-panel">
      <h3>③ 选段领办 → 同一调度批次 → 唯一主办凭据</h3>

      <h4>待入批领办（勾选同一裂缝的两组领办，提交同一个调度批次）</h4>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>选择</th><th>领办单号</th><th>裂缝身份</th><th>选段路段</th><th>重叠范围/依据</th><th>领办人</th><th>资格</th><th>状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="claim in pendingClaims" :key="claim.id" :data-testid="`claim-row-${claim.id}`">
              <td><input type="checkbox" :data-testid="`claim-select-${claim.id}`" v-model="selectedClaims[claim.id]" /></td>
              <td>{{ claim.no }}</td>
              <td>{{ claim.crack_no }}</td>
              <td>{{ claim.segment_no }}</td>
              <td class="small">{{ claim.overlap.label }}（{{ claim.overlap.length_m }}m）</td>
              <td>{{ claim.claimant || '—' }}</td>
              <td><span :class="claim.qualified ? 'ok-text' : 'warn-text'">{{ claim.qualified ? '有能力/合格' : '待核验' }}</span></td>
              <td>{{ claim.status }}</td>
            </tr>
            <tr v-if="!pendingClaims.length"><td colspan="8" class="empty-state">暂无待入批领办；可在上方检索结果中按路段领办。</td></tr>
          </tbody>
        </table>
      </div>
      <div class="page-actions batch-actions">
        <button class="btn primary" data-testid="crack-submit-batch" type="button"
          :disabled="!selectedClaimIds.length || busy === 'batch'" @click="submitSelectedBatch">
          提交同一个调度批次（已选 {{ selectedClaimIds.length }} 份）
        </button>
      </div>

      <h4>调度批次（办理后按桩号规则确定唯一补测主办，与请求先后无关）</h4>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>批次号</th><th>裂缝</th><th>同批领办/路段</th><th>状态</th><th>凭据</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="batch in batches" :key="batch.id" :data-testid="`batch-row-${batch.id}`">
              <td>{{ batch.no }}</td>
              <td>{{ batch.crack_no }}</td>
              <td class="small">
                <div v-for="(no, idx) in batch.claim_nos" :key="no">{{ no }} → {{ batch.segment_nos[idx] }}</div>
              </td>
              <td><span class="status-pill" :class="batch.status">{{ batch.status }}</span></td>
              <td>{{ batch.credential_id ? `CRK-ZB-${String(batch.credential_id).padStart(4, '0')}` : '尚未签发' }}</td>
              <td class="row-actions">
                <button v-if="batch.status !== '已办理' && batch.status !== '已接收'"
                  class="btn primary small-btn" type="button" :data-testid="`process-batch-${batch.id}`"
                  :disabled="busy === `process-${batch.id}`" @click="processBatch(batch)">
                  办理并签发主办凭据
                </button>
                <span v-else class="ok-text">已办理</span>
              </td>
            </tr>
            <tr v-if="!batches.length"><td colspan="6" class="empty-state">暂无调度批次。</td></tr>
          </tbody>
        </table>
      </div>

      <h4>主办凭据与受理接收（受理人按选段凭据确认实际接走的裂缝和路段）</h4>
      <div v-for="cred in credentials" :key="cred.id" class="cred-card" :data-testid="`credential-card-${cred.id}`">
        <div class="cred-head">
          <strong>{{ cred.no }}</strong>
          <span class="status-pill" :class="cred.status">{{ cred.status }}</span>
          <span class="muted small">批次 {{ cred.batch_no }} ｜ 裂缝 {{ cred.crack_no }} ｜ 签发 {{ cred.issued_at }}</span>
        </div>
        <p class="rule-line"><b>判定规则：</b>{{ cred.rule_name }}。{{ cred.rule_detail }}</p>
        <div class="party-box lead">
          <div class="party-title">唯一补测主办：{{ cred.lead.segment_no }}（{{ cred.lead.segment_range.label }}）／{{ cred.lead.claimant || '—' }}</div>
          <div>当次主办范围：<b>{{ cred.lead.scope.label }}</b>（{{ cred.lead.scope.length_m }} 米）</div>
          <div class="basis">{{ cred.lead.basis }}</div>
        </div>
        <div v-for="co in cred.co_organizers" :key="co.claim_id" class="party-box co">
          <div class="party-title">协办依据：{{ co.segment_no }}（{{ co.segment_range.label }}）／{{ co.claimant || '—' }}</div>
          <div>协办范围：<b>{{ co.scope.label }}</b>（{{ co.scope.length_m }} 米）｜依据类型：{{ co.basis_type }}</div>
          <div class="basis">{{ co.basis }}</div>
        </div>
        <div class="coord-line small muted">
          原检索坐标（主办侧）：{{ coordSummary(cred.original_search_coordinates) }}；
          共保存 {{ cred.all_search_coordinates.length }} 组检索坐标。
        </div>
        <div class="receive-row">
          <template v-if="cred.status !== '已接收'">
            <input v-model="receiverInputs[cred.id]" :data-testid="`receive-receiver-${cred.id}`"
              class="receiver-input" placeholder="受理人姓名" />
            <button class="btn primary" type="button" :data-testid="`receive-credential-${cred.id}`"
              :disabled="busy === `receive-${cred.id}`" @click="receiveCredential(cred)">
              按选段凭据确认接收
            </button>
          </template>
          <span v-else class="ok-text" data-testid="`cred-received-${cred.id}`">
            已由 {{ cred.receiver }} 于 {{ cred.received_at }} 受理，接收记录 CRK-JS-{{ String(cred.receipt_id).padStart(4, '0') }} 生效
          </span>
        </div>
      </div>
      <p v-if="!credentials.length" class="empty-state">尚无主办凭据；办理调度批次后在此展示唯一主办、协办依据与原检索坐标。</p>
    </section>

    <!-- 4. 病害交接清单 -->
    <section class="panel" data-testid="handover-panel">
      <h3>④ 病害交接清单（路段归段结果同步）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>裂缝身份</th><th>方向</th><th>桩号范围</th><th>交接状态</th><th>归段分组（路段 / 角色 / 采用范围）</th><th>接收</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in handover" :key="item.crack_id" :data-testid="`handover-row-${item.crack_id}`">
              <td><strong>{{ item['裂缝编号'] }}</strong></td>
              <td>{{ item['行车方向'] ?? '—' }}</td>
              <td>{{ rangeLabel(item.span) }}</td>
              <td><span class="status-pill" :class="item.handover_status">{{ item.handover_status }}</span></td>
              <td>
                <div v-for="g in item.groups" :key="`${g.segment_id}-${g.role}`" class="group-line">
                  <span class="role-tag" :class="g.role === '主办' ? 'lead' : g.role === '协办' ? 'co' : 'geo'">{{ g.role }}</span>
                  {{ g.segment_no }} ｜ {{ g.scope.label }}
                  <span v-if="g.credential_no" class="muted">（{{ g.credential_no }}）</span>
                </div>
              </td>
              <td class="small">
                <span v-if="item.receipt" class="ok-text">{{ item.receipt.no }}<br />{{ item.receipt.receiver }}</span>
                <span v-else class="muted">未接收</span>
              </td>
            </tr>
            <tr v-if="!handover.length"><td colspan="6" class="empty-state">交接清单为空。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 5. 生效接收记录（桩号范围快照可还原） -->
    <section class="panel" data-testid="receipt-panel">
      <h3>⑤ 生效接收记录（当时采用的桩号范围快照）</h3>
      <div v-for="receipt in receipts" :key="receipt.id" class="receipt-card" :data-testid="`receipt-row-${receipt.id}`">
        <div class="cred-head">
          <strong>{{ receipt.no }}</strong>
          <span class="ok-text">{{ receipt.status }}</span>
          <span class="muted small">凭据 {{ receipt.credential_no }} ｜ 裂缝 {{ receipt.crack_no }} ｜ 受理人 {{ receipt.receiver }} ｜ {{ receipt.received_at }}</span>
        </div>
        <ul class="receipt-items">
          <li v-for="item in receipt.items" :key="item.selection_id">
            <span class="role-tag" :class="item.role === '主办' ? 'lead' : 'co'">{{ item.role }}</span>
            {{ item.segment_no }} ｜ 采用桩号范围 <b>{{ item.adopted_scope.label }}</b>（{{ item.adopted_scope.length_m }}m）
            <span class="muted">｜路段当时范围 {{ item.segment_range_snapshot.label }}</span>
          </li>
        </ul>
        <p class="muted small">{{ receipt.snapshot_note }}</p>
      </div>
      <p v-if="!receipts.length" class="empty-state">尚无生效接收记录。</p>
    </section>

    <!-- 登记裂缝弹窗 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="crack-create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记裂缝（含桩号与行车方向）</h3>
        <label class="create-field"><span>裂缝编号 *（全局唯一身份）</span>
          <input v-model="createForm['裂缝编号']" data-testid="crack-create-no" required placeholder="如 CRACK-K20990-E" /></label>
        <label class="create-field"><span>裂缝类型 *</span>
          <input v-model="createForm['裂缝类型']" data-testid="crack-create-type" required placeholder="如 纵向裂缝" /></label>
        <label class="create-field"><span>裂缝长度 *</span>
          <input v-model="createForm['裂缝长度']" data-testid="crack-create-length" required placeholder="如 40" /></label>
        <label class="create-field"><span>裂缝宽度</span>
          <input v-model="createForm['裂缝宽度']" data-testid="crack-create-width" placeholder="如 1.2" /></label>
        <label class="create-field"><span>行车方向 *（同桩号反向按此隔离）</span>
          <select v-model="createForm['行车方向']" data-testid="crack-create-direction" required>
            <option value="">请选择</option>
            <option value="东行">东行</option>
            <option value="西行">西行</option>
          </select></label>
        <label class="create-field"><span>起点桩号 *（裂缝原身份锚点）</span>
          <input v-model="createForm['起点桩号']" data-testid="crack-create-start" required placeholder="K20+990" /></label>
        <label class="create-field"><span>终点桩号（点裂缝与起点相同）</span>
          <input v-model="createForm['终点桩号']" data-testid="crack-create-end" placeholder="K21+030" /></label>
        <label class="create-field"><span>负责人</span>
          <input v-model="createForm['负责人']" data-testid="crack-create-owner" /></label>
        <label class="create-field"><span>附注</span>
          <input v-model="createForm['附注']" data-testid="crack-create-note" /></label>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="crack-create-cancel" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="crack-create-submit" type="submit" :disabled="creating">{{ creating ? '提交中…' : '确认登记' }}</button>
        </div>
      </form>
    </div>

    <!-- 裂缝档案弹窗：拆段重开仍只有一个身份 -->
    <div v-if="showDossier" class="modal-backdrop" data-testid="crack-dossier-modal" @click.self="showDossier = false">
      <div class="modal dossier-modal">
        <div class="modal-head-row">
          <h3>裂缝档案（单一身份）</h3>
          <button class="btn ghost" type="button" data-testid="crack-dossier-close" @click="showDossier = false">关闭</button>
        </div>
        <template v-if="dossierEntry">
          <p><b>{{ dossierEntry['裂缝编号'] }}</b>（id={{ dossierEntry.id }}）｜{{ dossierEntry['裂缝类型'] }}｜
            {{ dossierEntry['行车方向'] }}｜{{ dossierEntry['起点桩号'] }}～{{ dossierEntry['终点桩号'] }}</p>
          <template v-if="dossierHandover">
            <h4>当次主办范围</h4>
            <p>{{ rangeLabel(dossierHandover.lead_scope) || '尚未办理主办' }}</p>
            <h4>协办</h4>
            <ul v-if="dossierHandover.co_organizers?.length">
              <li v-for="co in dossierHandover.co_organizers" :key="co.claim_id">
                {{ co.segment_no }}：{{ co.scope.label }} —— {{ co.basis }}
              </li>
            </ul>
            <p v-else class="muted">无协办</p>
            <h4>原检索坐标</h4>
            <pre class="coord-json">{{ JSON.stringify(dossierHandover.original_search_coordinates, null, 2) }}</pre>
            <h4>凭据 / 接收</h4>
            <p v-if="dossierHandover.credential">凭据 {{ dossierHandover.credential.no }}（{{ dossierHandover.credential.status }}）</p>
            <p v-if="dossierHandover.receipt">接收 {{ dossierHandover.receipt.no }}｜受理人 {{ dossierHandover.receipt.receiver }}</p>
          </template>
        </template>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import type { EntryRow } from '@/data/types'
import {
  adjustSegmentBoundary,
  createBatch,
  createClaim,
  getCrackDetail,
  handoverList,
  listBatches,
  listClaims,
  listCredentials,
  listCrackIdentities,
  listReceipts,
  listSegments,
  loadDemoScenario,
  processBatch as processBatchApi,
  receiveCredential as receiveCredentialApi,
  receiveSegmentAttribution,
  registerCrack,
  searchCracks,
  type Batch,
  type Claim,
  type Credential,
  type HandoverRow,
  type Receipt,
  type SearchHit,
  type RangeSnapshot,
  type SegmentHit,
} from '@/api/crack-handover'

const segments = ref<EntryRow[]>([])
const identityTotal = ref(0)
const results = ref<SearchHit[]>([])
const searchTotal = ref(0)
const claims = ref<Claim[]>([])
const batches = ref<Batch[]>([])
const credentials = ref<Credential[]>([])
const receipts = ref<Receipt[]>([])
const handover = ref<HandoverRow[]>([])

const filters = reactive({ segmentId: '' as string | number, direction: '', station: '', stationFrom: '', stationTo: '' })
const claimantName = ref('')
const selectedClaims = reactive<Record<number, boolean>>({})
const receiverInputs = reactive<Record<number, string>>({})
const boundaryForm = reactive<Record<number, { start: string; end: string; reason: string }>>({})

const showCreate = ref(false)
const creating = ref(false)
const createForm = reactive<Record<string, string>>({
  裂缝编号: '', 裂缝类型: '', 裂缝长度: '', 裂缝宽度: '', 行车方向: '',
  起点桩号: '', 终点桩号: '', 负责人: '', 附注: '',
})

const showDossier = ref(false)
const dossierEntry = ref<(EntryRow & { handover: unknown }) | null>(null)
const dossierHandover = computed<Record<string, any> | null>(
  () => (dossierEntry.value ? ((dossierEntry.value as any).handover as Record<string, any>) : null),
)

const busy = ref('')
const errorMessage = ref('')
const notice = ref('')
let noticeTimer: ReturnType<typeof setTimeout> | undefined

const pendingClaims = computed(() => claims.value.filter((c) => c.batch_id == null && c.status !== '已撤回'))
const selectedClaimIds = computed(() =>
  pendingClaims.value.filter((c) => selectedClaims[c.id]).map((c) => c.id),
)
const crossCount = computed(
  () => handover.value.filter((r) => r.groups.length > 1 || (r.co_organizers?.length ?? 0) > 0).length,
)

function rangeLabel(range: RangeSnapshot | null | undefined): string {
  if (!range) return '—'
  return range.label ?? `${range.start_label}～${range.end_label}`
}

function coordSummary(coords: Record<string, unknown> | null | undefined): string {
  if (!coords) return '—'
  const parts = [
    coords.segment_no ? `路段=${String(coords.segment_no)}` : '',
    coords.direction ? `方向=${String(coords.direction)}` : '',
    coords.station ? `桩号=${String(coords.station)}` : '',
  ].filter(Boolean)
  return parts.length ? parts.join('，') : '坐标已保存'
}

function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max)}…` : text
}

function flash(message: string) {
  notice.value = message
  if (noticeTimer) clearTimeout(noticeTimer)
  noticeTimer = setTimeout(() => { notice.value = '' }, 6000)
}

function showError(error: unknown) {
  errorMessage.value = error instanceof Error ? error.message : '操作失败，请稍后重试'
}

async function loadSegments() {
  const page = await listSegments()
  segments.value = page.items
  for (const seg of page.items) {
    const id = Number(seg.id)
    if (!boundaryForm[id]) {
      boundaryForm[id] = {
        start: String(seg['起点桩号'] ?? ''),
        end: String(seg['终点桩号'] ?? ''),
        reason: '',
      }
    }
  }
}

async function loadIdentities() {
  const page = await listCrackIdentities()
  identityTotal.value = page.total
}

async function runSearch() {
  errorMessage.value = ''
  const result = await searchCracks({
    segment_id: filters.segmentId || null,
    direction: filters.direction || null,
    station: filters.station || null,
    station_from: filters.stationFrom || null,
    station_to: filters.stationTo || null,
  })
  if ((result as unknown as { ok?: boolean }).ok === false) {
    throw new Error(result.message || '检索条件无法解析')
  }
  results.value = result.items
  searchTotal.value = result.total
}

function resetFilters() {
  filters.segmentId = ''
  filters.direction = ''
  filters.station = ''
  filters.stationFrom = ''
  filters.stationTo = ''
  void runSearch().catch(showError)
}

async function loadWorkflow() {
  const [claimPage, batchPage, credPage, receiptPage, hand] = await Promise.all([
    listClaims(),
    listBatches(),
    listCredentials(),
    listReceipts(),
    handoverList({}),
  ])
  claims.value = claimPage.items
  batches.value = batchPage.items
  credentials.value = credPage.items
  receipts.value = receiptPage.items
  handover.value = hand.items
  for (const cred of credPage.items) {
    if (receiverInputs[cred.id] === undefined) receiverInputs[cred.id] = '受理人'
  }
}

async function reloadAll() {
  errorMessage.value = ''
  try {
    await Promise.all([loadSegments(), loadIdentities()])
    await runSearch()
    await loadWorkflow()
  } catch (error) {
    showError(error)
  }
}

function openCreate() {
  for (const key of Object.keys(createForm)) createForm[key] = ''
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const values: Record<string, string> = {}
    for (const [key, value] of Object.entries(createForm)) {
      if (value.trim()) values[key] = value.trim()
    }
    const result = await registerCrack(values)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    flash(result.message)
    await reloadAll()
  } catch (error) {
    showError(error)
  } finally {
    creating.value = false
  }
}

async function doDemo() {
  busy.value = 'demo'
  errorMessage.value = ''
  try {
    const result = await loadDemoScenario()
    flash(result.message)
    await reloadAll()
  } catch (error) {
    showError(error)
  } finally {
    busy.value = ''
  }
}

async function claimFromHit(row: SearchHit, hit: SegmentHit) {
  const key = `claim-${row.id}-${hit.segment_id}`
  busy.value = key
  errorMessage.value = ''
  try {
    const claimant = claimantName.value.trim() || `${hit.路段编号}领办组`
    const result = await createClaim(row.id, {
      segment_id: hit.segment_id,
      direction: filters.direction || row['行车方向'] || '东行',
      claimant,
      station: filters.station || row.span?.start_label || null,
      search: { via: 'segment-search', query_direction: filters.direction || null },
    })
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await loadWorkflow()
  } catch (error) {
    showError(error)
  } finally {
    busy.value = ''
  }
}

async function submitSelectedBatch() {
  busy.value = 'batch'
  errorMessage.value = ''
  try {
    const result = await createBatch(selectedClaimIds.value)
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    for (const id of selectedClaimIds.value) selectedClaims[id] = false
    await loadWorkflow()
  } catch (error) {
    showError(error)
  } finally {
    busy.value = ''
  }
}

async function processBatch(batch: Batch) {
  busy.value = `process-${batch.id}`
  errorMessage.value = ''
  try {
    const result = await processBatchApi(batch.id)
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await loadWorkflow()
  } catch (error) {
    showError(error)
  } finally {
    busy.value = ''
  }
}

async function receiveCredential(cred: Credential) {
  busy.value = `receive-${cred.id}`
  errorMessage.value = ''
  try {
    const receiver = (receiverInputs[cred.id] ?? '').trim() || '受理人'
    const result = await receiveCredentialApi(cred.id, receiver)
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await loadWorkflow()
  } catch (error) {
    showError(error)
  } finally {
    busy.value = ''
  }
}

async function submitBoundary(seg: EntryRow) {
  const form = boundaryForm[Number(seg.id)]
  if (!form.start.trim() || !form.end.trim()) {
    showError('更正分界需要填写新的起点桩号和终点桩号（如 K20+000 / K21+000）')
    return
  }
  busy.value = `boundary-${seg.id}`
  errorMessage.value = ''
  try {
    const result = await adjustSegmentBoundary(Number(seg.id), {
      起点桩号: form.start.trim(),
      终点桩号: form.end.trim(),
      reason: form.reason.trim() || '分界更正',
    })
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await reloadAll()
  } catch (error) {
    showError(error)
  } finally {
    busy.value = ''
  }
}

async function receiveSegmentAttr(seg: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await receiveSegmentAttribution(Number(seg.id), '路段接收人')
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await loadSegments()
  } catch (error) {
    showError(error)
  }
}

async function openDossier(crackId: number) {
  errorMessage.value = ''
  try {
    const result = await getCrackDetail(crackId)
    if (!result.ok) throw new Error('裂缝档案读取失败')
    dossierEntry.value = result.entry
    showDossier.value = true
  } catch (error) {
    showError(error)
  }
}

onMounted(() => {
  void reloadAll()
})
</script>

<style scoped>
.panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px 18px;
  margin: 16px 0;
}
.panel h3 { margin: 0 0 10px; font-size: 17px; color: #173c32; }
.panel h4 { margin: 18px 0 8px; font-size: 14px; color: #344e40; }
.banner { padding: 10px 14px; border-radius: 8px; font-size: 13px; }
.error-text.banner { background: #fef3f2; border: 1px solid #fecdca; }
.notice-text.banner { background: #ecfdf3; border: 1px solid #abefc6; color: #067647; }
.muted { color: var(--muted); }
.small { font-size: 12px; }
.ok-text { color: #067647; font-size: 12px; }
.warn-text { color: #b54708; font-size: 12px; }
.filter-item select, .create-field select, .boundary-inputs input, .receiver-input {
  font: inherit;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  background: #fff;
}
.filter-item select { min-width: 170px; }
.hit-list { display: flex; flex-direction: column; gap: 4px; }
.hit-chip {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  background: #f2f6f3; border: 1px solid var(--border); border-radius: 6px; padding: 4px 8px;
  font-size: 12px;
}
.hit-seg { font-weight: 700; color: #173c32; }
.hit-range { color: #50665e; }
.claim-link { font-size: 12px; min-height: auto; }
.dir-tag { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; }
.dir-tag.east { background: #e0ecff; color: #1849a9; }
.dir-tag.west { background: #fef0c7; color: #b54708; }
.status-pill { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; background: #eef2f0; color: #344e40; white-space: nowrap; }
.status-pill.已提交 { background: #e0ecff; color: #1849a9; }
.status-pill.已办理, .status-pill.已签发 { background: #fef0c7; color: #b54708; }
.status-pill.已接收 { background: #dcfae6; color: #067647; }
.batch-actions { margin: 10px 0 4px; }
.small-btn { min-height: auto; padding: 4px 10px; font-size: 12px; }
.boundary-inputs { display: flex; gap: 6px; flex-wrap: wrap; }
.boundary-inputs input { width: 96px; padding: 6px 8px; font-size: 12px; }
.boundary-inputs .reason-input { width: 130px; }
.cred-card, .receipt-card {
  border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; margin: 10px 0;
  background: #fbfdfb;
}
.cred-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.rule-line { font-size: 12.5px; color: #344e40; line-height: 1.7; margin: 6px 0; }
.party-box { border-radius: 8px; padding: 8px 12px; margin: 8px 0; font-size: 13px; line-height: 1.7; }
.party-box.lead { background: #e8f3ec; border: 1px solid #b7d8c2; }
.party-box.co { background: #f4f6f8; border: 1px solid var(--border); }
.party-title { font-weight: 700; color: #173c32; }
.basis { color: #50665e; font-size: 12.5px; }
.coord-line { margin: 6px 0; }
.receive-row { display: flex; gap: 10px; align-items: center; margin-top: 10px; flex-wrap: wrap; }
.receiver-input { width: 220px; }
.role-tag { display: inline-block; min-width: 34px; text-align: center; padding: 1px 8px; border-radius: 6px; font-size: 12px; margin-right: 4px; }
.role-tag.lead { background: #175849; color: #fff; }
.role-tag.co { background: #dce9cc; color: #163e32; }
.role-tag.geo { background: #eef2f0; color: #50665e; }
.group-line { font-size: 12.5px; line-height: 1.9; }
.receipt-items { margin: 6px 0; padding-left: 0; list-style: none; }
.receipt-items li { font-size: 13px; line-height: 1.9; }
.modal-head-row { display: flex; align-items: center; justify-content: space-between; }
.dossier-modal { width: min(720px, 100%); }
.coord-json { background: #1e293b; color: #dbeafe; border-radius: 8px; padding: 10px 12px; font-size: 12px; overflow-x: auto; white-space: pre-wrap; word-break: break-all; }
.create-field select { width: 100%; box-sizing: border-box; }
</style>
