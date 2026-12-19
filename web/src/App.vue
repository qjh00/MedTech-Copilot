<script setup>
// MedTech Copilot — iter-v3.2 前端重写（Tab化 + 账号 + 持久化 + 折叠优化）
import { ref, reactive, computed, onMounted, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

// ====== 历史回答折叠状态 ======
const expandedHistory = reactive({}) // { runId: boolean }，默认 false = 收起

function toggleHistory(runId) {
  expandedHistory[runId] = !expandedHistory[runId]
}

// ====== 持久化 Key ======
const LS = {
  user: 'mtp_user',
  token: 'mtp_token',
  tokenExpires: 'mtp_token_expires',
  messages: 'mtp_messages',
  wo: 'mtp_wo',
  woText: 'mtp_wo_text',
}

const ROLE_LABELS = { admin: '管理员', engineer: '售后工程师', viewer: '只读访客' }
function roleLabel(role) { return ROLE_LABELS[role] || role || '' }

// ====== 账号管理 ======
const currentUser = ref(null) // { id, username, role, avatar }
const showLogin = ref(false)
const loginForm = reactive({ username: '', password: '' })
const loggingIn = ref(false)
const LOGIN_REQUIRED = true // 是否强制登录
const authToken = ref(localStorage.getItem(LS.token) || '')

function _restoreUser() {
  try {
    const raw = localStorage.getItem(LS.user)
    if (raw) currentUser.value = JSON.parse(raw)
  } catch (e) {
    currentUser.value = null
  }
}

function _persistUser() {
  if (currentUser.value) {
    localStorage.setItem(LS.user, JSON.stringify(currentUser.value))
  } else {
    localStorage.removeItem(LS.user)
  }
}

function _saveSession(data) {
  const token = data && data.token ? data.token : ''
  const u = (data && data.user) || {}
  authToken.value = token
  localStorage.setItem(LS.token, token)
  localStorage.setItem(LS.tokenExpires, (data && data.expires_at) || '')
  currentUser.value = {
    id: u.id,
    username: u.username,
    role: u.role,
    avatar: (u.username || '?')[0].toUpperCase(),
  }
  _persistUser()
  _loadUserCache(currentUser.value.id)
}

function _clearSession() {
  authToken.value = ''
  localStorage.removeItem(LS.token)
  localStorage.removeItem(LS.tokenExpires)
  currentUser.value = null
  _persistUser()
  _resetUserState()
  _clearLegacyGlobalCache()
}

// ====== 用户维度本地缓存（D-01：同浏览器切换账号不串数据） ======
let _storageUserId = ''

function _scopedKey(base) {
  return _storageUserId ? `${base}::${_storageUserId}` : ''
}

function _readScoped(base, userId) {
  try {
    return localStorage.getItem(`${base}::${userId}`)
  } catch (e) {
    return null
  }
}

function _clearLegacyGlobalCache() {
  // 旧版用全局 key 存历史消息/草稿，升级后清理，避免下一个登录账号读到上一个账号缓存
  try {
    localStorage.removeItem(LS.messages)
    localStorage.removeItem(LS.wo)
    localStorage.removeItem(LS.woText)
  } catch (e) {}
}

function _loadUserCache(userId) {
  _storageUserId = ''
  _clearLegacyGlobalCache()
  const uid = userId ? String(userId) : ''
  if (!uid) {
    messages.value = []
    wo.value = null
    woText.value = ''
    woOriginalText.value = ''
    return
  }
  _restoreMessages(uid)
  _restoreWo(uid)
  _storageUserId = uid
}

function _resetUserState() {
  _storageUserId = ''
  Object.keys(expandedHistory).forEach((k) => delete expandedHistory[k])
  question.value = ''
  swVersion.value = ''
  querying.value = false
  messages.value = []

  woText.value = ''
  woOriginalText.value = ''
  woLoading.value = false
  wo.value = null
  woActing.value = false
  woLoadId.value = null
  woHistory.value = []
  woHistoryLoading.value = false
  woHistoryStatus.value = ''

  users.value = []
  usersLoading.value = false
  usersActing.value = false
  createUserDialog.visible = false
  createUserDialog.username = ''
  createUserDialog.password = ''
  createUserDialog.role = 'engineer'
  resetPwdDialog.visible = false
  resetPwdDialog.userId = ''
  resetPwdDialog.username = ''
  resetPwdDialog.newPassword = ''
  changePwdDialog.visible = false
  changePwdDialog.oldPassword = ''
  changePwdDialog.newPassword = ''
  changePwdDialog.confirmPassword = ''
  changePwdSubmitting.value = false

  govIssues.value = []
  govLoading.value = false
  govScanning.value = false
  govFilter.type = ''
  govFilter.status = ''

  uploadForm.file = null
  uploadForm.title = ''
  uploadForm.source = ''
  uploadForm.license = ''
  uploadForm.rev = ''
  uploadFileList.value = []
  if (uploadRef.value && uploadRef.value.clearFiles) uploadRef.value.clearFiles()
  uploading.value = false
  uploadResult.value = null
  uploadError.value = ''

  loginForm.username = ''
  loginForm.password = ''
  loggingIn.value = false
  activeTab.value = 'chat'
}

function authHeaders(extra) {
  const headers = { ...(extra || {}) }
  if (authToken.value) headers.Authorization = `Bearer ${authToken.value}`
  return headers
}

async function doLogin() {
  if (!loginForm.username.trim() || !loginForm.password.trim()) {
    ElMessage.warning('请输入用户名和密码')
    return
  }
  loggingIn.value = true
  try {
    const data = await apiPost('/api/auth/login', {
      username: loginForm.username.trim(),
      password: loginForm.password,
    })
    if (!data || !data.token) {
      throw new Error((data && data.error && data.error.message) || '用户名或密码错误')
    }
    _saveSession(data)
    loginForm.username = ''
    loginForm.password = ''
    restoreHandoffs()
    loadGovIssues()
  } catch (err) {
    ElMessage.error(err.message || '登录失败，请检查用户名密码')
  } finally {
    loggingIn.value = false
  }
}

function doLogout() {
  ElMessageBox.confirm('确定退出登录？', '退出', { confirmButtonText: '退出', cancelButtonText: '取消', type: 'info' })
    .then(async () => {
      try { await apiPost('/api/auth/logout', {}) } catch (e) {}
      _clearSession()
      // 本地缓存按用户 id 分 key 保留；当前页面的内存状态由 _resetUserState 清空
      ElMessage.success('已退出登录')
    }).catch(() => {})
}

// ====== 顶部 Tab ======
const activeTab = ref('chat') // chat | workorder | knowledge | users

// ====== 账号管理（仅 admin） ======
const USER_ROLES = [
  { value: 'admin', label: '管理员' },
  { value: 'engineer', label: '售后工程师' },
  { value: 'viewer', label: '只读访客' },
]
const users = ref([])
const usersLoading = ref(false)
const usersActing = ref(false)
const createUserDialog = reactive({ visible: false, username: '', password: '', role: 'engineer' })
const resetPwdDialog = reactive({ visible: false, userId: '', username: '', newPassword: '' })
const changePwdDialog = reactive({ visible: false, oldPassword: '', newPassword: '', confirmPassword: '' })
const changePwdSubmitting = ref(false)

async function loadUsers() {
  usersLoading.value = true
  try {
    const data = await apiRequest('/api/users')
    users.value = data.users || []
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    usersLoading.value = false
  }
}

watch(activeTab, (tab) => {
  if (tab === 'users' && currentUser.value && currentUser.value.role === 'admin') {
    loadUsers()
  }
  if (tab === 'workorder' && currentUser.value) {
    loadWoHistory()
  }
})

function openCreateUser() {
  createUserDialog.username = ''
  createUserDialog.password = ''
  createUserDialog.role = 'engineer'
  createUserDialog.visible = true
}

async function submitCreateUser() {
  const username = createUserDialog.username.trim()
  if (!/^[A-Za-z0-9._-]{3,32}$/.test(username)) {
    ElMessage.warning('用户名需为 3–32 位，仅可包含字母、数字、点、下划线、连字符')
    return
  }
  if (createUserDialog.password.length < 8) {
    ElMessage.warning('初始密码至少 8 位')
    return
  }
  usersActing.value = true
  try {
    await apiPost('/api/users', {
      username,
      password: createUserDialog.password,
      role: createUserDialog.role,
    })
    createUserDialog.visible = false
    ElMessage.success('已创建（首次登录需改密）')
    await loadUsers()
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    usersActing.value = false
  }
}

async function updateUserRole(user, role) {
  usersActing.value = true
  try {
    await apiRequest(`/api/users/${user.id}`, { method: 'PATCH', body: { role } })
    ElMessage.success('角色已更新')
    await loadUsers()
  } catch (err) {
    ElMessage.error(err.message)
    await loadUsers()
  } finally {
    usersActing.value = false
  }
}

async function toggleUserStatus(user) {
  const disabling = user.status === 'active'
  const actionText = disabling ? '停用' : '启用'
  try {
    await ElMessageBox.confirm(
      disabling ? `停用后「${user.username}」的所有会话将立即失效，确定停用？` : `确定启用「${user.username}」？`,
      actionText,
      { confirmButtonText: actionText, cancelButtonText: '取消', type: 'warning' }
    )
  } catch { return }
  usersActing.value = true
  try {
    await apiPost(`/api/users/${user.id}/${disabling ? 'disable' : 'enable'}`, {})
    ElMessage.success(disabling ? '已停用' : '已启用')
    await loadUsers()
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    usersActing.value = false
  }
}

function openResetPwd(user) {
  resetPwdDialog.userId = user.id
  resetPwdDialog.username = user.username
  resetPwdDialog.newPassword = ''
  resetPwdDialog.visible = true
}

async function submitResetPwd() {
  if (resetPwdDialog.newPassword.length < 8) {
    ElMessage.warning('新密码至少 8 位')
    return
  }
  usersActing.value = true
  try {
    await apiPost(`/api/users/${resetPwdDialog.userId}/reset-password`, {
      new_password: resetPwdDialog.newPassword,
    })
    resetPwdDialog.visible = false
    ElMessage.success('已重置，该用户需重新登录并改密')
    await loadUsers()
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    usersActing.value = false
  }
}

function openChangePwd() {
  changePwdDialog.oldPassword = ''
  changePwdDialog.newPassword = ''
  changePwdDialog.confirmPassword = ''
  changePwdDialog.visible = true
}

async function submitChangePwd() {
  if (changePwdDialog.newPassword.length < 8) {
    ElMessage.warning('新密码至少 8 位')
    return
  }
  if (changePwdDialog.newPassword !== changePwdDialog.confirmPassword) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  if (changePwdDialog.newPassword === changePwdDialog.oldPassword) {
    ElMessage.warning('新密码不能与原密码相同')
    return
  }
  changePwdSubmitting.value = true
  try {
    await apiPost('/api/auth/change-password', {
      old_password: changePwdDialog.oldPassword,
      new_password: changePwdDialog.newPassword,
    })
    changePwdDialog.visible = false
    _clearSession()
    ElMessage.success('密码已修改，请重新登录')
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    changePwdSubmitting.value = false
  }
}

// ====== 统一请求封装 ======
let _sessionExpiredNotified = false
function _handleUnauthorized() {
  const hadToken = !!authToken.value
  _clearSession()
  if (hadToken && !_sessionExpiredNotified) {
    _sessionExpiredNotified = true
    ElMessage.error('登录已失效，请重新登录')
    setTimeout(() => { _sessionExpiredNotified = false }, 3000)
  }
}

async function apiRequest(url, { method = 'GET', body, headers = {}, isForm = false } = {}) {
  const h = authHeaders(headers)
  const init = { method, headers: h }
  if (isForm) {
    init.body = body
  } else if (body !== undefined) {
    h['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch(url, init)
  } catch (e) {
    throw new Error('网络异常，请稍后重试')
  }
  const data = await res.json().catch(() => null)
  if (!res.ok || (data && data.ok === false)) {
    const code = data && data.error && data.error.code
    if (code === 'NOT_AUTHORIZED' || res.status === 401) _handleUnauthorized()
    const msg = data && data.error && data.error.message
      ? data.error.message
      : `请求失败（HTTP ${res.status}）`
    throw new Error(msg)
  }
  return data
}

async function apiPost(url, body) {
  return apiRequest(url, { method: 'POST', body })
}

// ====================================================================
// 模块 A：智能问答
// ====================================================================
const question = ref('')
const swVersion = ref('')
const querying = ref(false)
const messages = ref([])

function _restoreMessages(userId) {
  try {
    const raw = _readScoped(LS.messages, userId)
    messages.value = raw ? (JSON.parse(raw) || []) : []
  } catch (e) { messages.value = [] }
}

watch(messages, () => {
  const key = _scopedKey(LS.messages)
  if (!key) return
  try { localStorage.setItem(key, JSON.stringify(messages.value)) } catch (e) {}
}, { deep: true, flush: 'sync' })

async function submitQuestion() {
  if (!question.value.trim()) {
    ElMessage.warning('请输入问题后再提交')
    return
  }
  querying.value = true
  try {
    const data = await apiPost('/api/chat/query', {
      question: question.value.trim(),
      sw_version: swVersion.value.trim() || undefined
    })
    const newItem = {
      question: question.value.trim(),
      swVersion: swVersion.value.trim(),
      runId: data.run_id,
      state: data.state,
      answer: data.answer,
      citations: data.citations || [],
      refusalReason: data.refusal_reason,
      aiNotice: data.ai_notice,
      confirmStatus: 'none',
      note: '',
      // 引用资料默认全部**收起**（避免占比太大）
      expanded: Object.fromEntries((data.citations || []).map((_, i) => [i, false])),
      handoffRecord: null,
      confirming: false,
      handingOff: false
    }
    messages.value.unshift(newItem) // 最新在头部
    question.value = ''
    swVersion.value = ''
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    querying.value = false
  }
}

async function submitConfirm(item, action) {
  item.confirming = true
  try {
    await apiPost('/api/chat/confirm', { msg_id: item.runId, action, note: item.note.trim() || undefined })
    item.confirmStatus = action === 'confirm' ? 'confirmed' : 'returned'
    ElMessage.success(action === 'confirm' ? '已确认无误' : '已退回修改')
  } catch (err) { ElMessage.error(err.message) }
  finally { item.confirming = false }
}

async function _copyText(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch (e) {}
  try {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.setAttribute('readonly', '')
    ta.style.position = 'fixed'
    ta.style.top = '-9999px'
    ta.style.left = '-9999px'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.focus()
    ta.select()
    ta.setSelectionRange(0, ta.value.length)
    const ok = document.execCommand('copy')
    document.body.removeChild(ta)
    return !!ok
  } catch (e) {
    return false
  }
}

async function copyAnswer(item) {
  if (await _copyText(item.answer || '')) ElMessage.success('已复制')
  else ElMessage.error('复制失败')
}

function _handoffFromApi(rec) {
  return {
    handoffId: rec.handoff_id,
    msgId: rec.msg_id,
    question: rec.question || '',
    conclusion: rec.conclusion || '',
    reason: rec.reason || '',
    extraNote: rec.extra_note || '',
    status: rec.status || 'handed_off',
    createdAt: rec.created_at || null,
    updatedAt: rec.updated_at || null,
    processedBy: rec.processed_by || null,
    processedAt: rec.processed_at || null,
    dirty: false,
    saving: false,
    processing: false,
    legacy: false,
    missing: false,
  }
}

function _handoffReadonly(r) {
  return !r || r.status === 'processed' || r.legacy || r.missing
}

function _handoffFromLegacy(r, msgId, extra) {
  return {
    msgId,
    question: r.question || '',
    conclusion: r.conclusion || '',
    reason: r.reason || '',
    extraNote: r.extraNote || r.extra_note || '',
    status: r.status || null,
    createdAt: r.createdAt || r.created_at || null,
    updatedAt: r.updatedAt || r.updated_at || null,
    processedBy: r.processedBy || null,
    processedAt: r.processedAt || null,
    dirty: false, saving: false, processing: false, missing: false, legacy: false,
    ...(extra || {}),
  }
}

async function restoreHandoffs() {
  for (const item of messages.value) {
    const r = item.handoffRecord
    if (!r) continue
    const msgId = r.msgId || r.msg_id || item.runId
    if (r.handoffId) {
      try {
        const data = await apiRequest(`/api/handoff/${r.handoffId}`)
        item.handoffRecord = _handoffFromApi(data.handoff)
      } catch (err) {
        item.handoffRecord = _handoffFromLegacy(r, msgId, { missing: true })
      }
    } else if (msgId) {
      try {
        const data = await apiRequest(`/api/handoff/by-msg/${encodeURIComponent(msgId)}`)
        if (data.handoff) {
          item.handoffRecord = _handoffFromApi(data.handoff)
        } else {
          // 迁移前本地旧交接记录：没有服务端交接单 → 退回旧只读展示，不伪造状态
          item.handoffRecord = _handoffFromLegacy(r, msgId, { legacy: true })
        }
      } catch (err) {
        item.handoffRecord = _handoffFromLegacy(r, msgId, { legacy: true })
      }
    }
  }
}

async function submitHandoff(item) {
  if (item.handoffRecord && item.handoffRecord.handoffId) {
    // 幂等：保留本地尚未保存的交接单编辑内容，不用服务端旧值覆盖
    ElMessage.success(item.handoffRecord.dirty ? '已生成交接单（未保存修改已保留）' : '已生成交接单')
    return
  }
  item.handingOff = true
  try {
    const data = await apiPost('/api/chat/handoff', { msg_id: item.runId })
    item.handoffRecord = _handoffFromApi(data.handoff_record)
    ElMessage.success('已生成交接单')
  } catch (err) { ElMessage.error(err.message) }
  finally { item.handingOff = false }
}

function fmtLocalTime(utc) {
  if (!utc) return ''
  const d = new Date(String(utc).replace(' ', 'T') + 'Z')
  if (isNaN(d.getTime())) return String(utc)
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

async function saveHandoff(item) {
  const r = item.handoffRecord
  if (!r || !r.handoffId || _handoffReadonly(r)) return
  r.saving = true
  try {
    const data = await apiRequest(`/api/handoff/${r.handoffId}`, {
      method: 'PATCH',
      body: {
        question: r.question,
        conclusion: r.conclusion,
        reason: r.reason,
        extra_note: r.extraNote,
      },
    })
    item.handoffRecord = _handoffFromApi(data.handoff)
    ElMessage.success('已保存')
  } catch (err) {
    ElMessage.error(err.message || '保存失败，请重试')
  } finally {
    if (item.handoffRecord) item.handoffRecord.saving = false
  }
}

async function processHandoff(item) {
  const r = item.handoffRecord
  if (!r || !r.handoffId || _handoffReadonly(r)) return
  try {
    await ElMessageBox.confirm('标记已处理后交接单转为只读且不可回退，确认继续？', '标记已处理', {
      confirmButtonText: '确认已处理', cancelButtonText: '取消', type: 'warning',
    })
  } catch { return }
  r.processing = true
  try {
    const data = await apiRequest(`/api/handoff/${r.handoffId}/process`, { method: 'POST' })
    item.handoffRecord = _handoffFromApi(data.handoff)
    ElMessage.success('已标记为已处理')
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    if (item.handoffRecord) item.handoffRecord.processing = false
  }
}

async function copyHandoff(item) {
  const r = item.handoffRecord
  if (!r) return
  let text
  if (r.handoffId) {
    const statusText = r.status === 'processed' ? '已处理' : '已生成交接单'
    text = [
      `【转人工交接单】#H-${r.handoffId}`,
      `状态：${statusText}`,
      `问题原文：${r.question || ''}`,
      `系统结论：${r.conclusion || ''}`,
      `转人工原因：${r.reason || ''}`,
      `补充说明：${r.extraNote || '（无）'}`,
      `创建时间：${fmtLocalTime(r.createdAt)}`,
    ].join('\n')
  } else {
    text = `问题原文：${r.question || ''}\n结论：${r.conclusion || ''}\n原因：${r.reason || ''}\n创建时间：${fmtLocalTime(r.createdAt || r.created_at)}`
  }
  if (await _copyText(text)) {
    if (r.dirty) ElMessage.warning('已复制当前内容（尚未保存）')
    else ElMessage.success('交接单已复制')
  } else {
    ElMessage.error('复制失败')
  }
}

// ====================================================================
// 模块 B：工单草稿
// ====================================================================
const WO_FIELD_LABELS = { customer_contact: '客户/联系信息', device_model: '设备型号', serial_udi: '序列号/UDI', fault_symptom: '故障现象描述', occurred_at: '发生时间' }
const WO_FIELD_KEYS = Object.keys(WO_FIELD_LABELS)
const WO_FAULT_CLASSES = ['显示异常', '电源异常', '软件故障', '附件故障', '其他']
const WO_SEVERITIES = ['高', '中', '低']
const WO_RISK_REASON_LABELS = { danger_keyword: '命中确定性险情规则', model_review: '模型要求风险复核', risk_assessment_incomplete: '模型未提供完整风险判断', lora_fallback: 'LoRA 故障后已回退备用模型' }

const woText = ref('')
const woOriginalText = ref('')
const woLoading = ref(false)
const wo = ref(null)
const woActing = ref(false)
const woLoadId = ref(null)
const woHistory = ref([])
const woHistoryLoading = ref(false)
const woHistoryStatus = ref('')
const WO_STATUS_LABELS = { draft: '待人工确认', confirmed: '已确认', exported: '已导出', pushed: '已推送', discarded: '已放弃' }

function _restoreWo(userId) {
  try {
    const rawWo = _readScoped(LS.wo, userId)
    const rawText = _readScoped(LS.woText, userId)
    wo.value = rawWo ? JSON.parse(rawWo) : null
    woText.value = rawText || ''
    woOriginalText.value = woText.value
  } catch (e) {
    wo.value = null
    woText.value = ''
    woOriginalText.value = ''
  }
}

watch(wo, () => {
  const key = _scopedKey(LS.wo)
  if (!key) return
  try {
    if (wo.value) localStorage.setItem(key, JSON.stringify(wo.value))
    else localStorage.removeItem(key)
  } catch (e) {}
}, { deep: true, flush: 'sync' })
watch(woText, (v) => {
  const key = _scopedKey(LS.woText)
  if (!key) return
  try { localStorage.setItem(key, v || '') } catch (e) {}
}, { flush: 'sync' })

function normalizeWoRisk(data) {
  if (data.risk && typeof data.risk === 'object') return data.risk
  return { risk_signal: null, risk_evidence: null, risk_review_required: null, assessment_status: 'incomplete', ack_required: true, reasons: ['risk_assessment_incomplete'] }
}

function applyWoDraft(data) {
  const fields = JSON.parse(JSON.stringify(data.fields || {}))
  const category = { ...(data.category || { fault_class: data.category_major, severity: data.severity }) }
  const risk = normalizeWoRisk(data)
  const savedAck = !!(data.risk_ack && data.risk_ack.acknowledged)
  wo.value = {
    draftId: data.draft_id, status: data.status, category, fields,
    missing: data.missing || [], questions: data.questions || [], notices: data.notices || [],
    aeNotice: !!data.ae_notice, risk, riskAck: false, exportAck: false,
    riskAckSaved: savedAck, riskAckRecord: data.risk_ack || null,
    original: { category_major: category.fault_class, severity: category.severity,
      ...Object.fromEntries(WO_FIELD_KEYS.map((k) => [k, (fields[k] || {}).value ?? null])) },
    changes: data.changes || [], exportPayload: null
  }
  if (Object.prototype.hasOwnProperty.call(data, 'source_text')) {
    woOriginalText.value = data.source_text || ''
  }
}

function woHasUnsavedChanges() {
  const hasFieldEdits = !!wo.value && Object.keys(collectWoEdits()).length > 0
  const hasTextEdit = woText.value !== woOriginalText.value
  return hasFieldEdits || hasTextEdit
}

async function confirmUnsavedWoChanges() {
  if (!woHasUnsavedChanges()) return true
  try {
    await ElMessageBox.confirm(
      '当前草稿有未保存的修改，加载其他草稿会覆盖这些修改，确定继续？',
      '未保存修改',
      { confirmButtonText: '继续加载', cancelButtonText: '取消', type: 'warning' }
    )
    return true
  } catch { return false }
}

const woDraftAckRequired = computed(() => {
  const w = wo.value; return !!w && w.status === 'draft' && (!w.risk || w.risk.ack_required === true || w.risk.assessment_status !== 'complete')
})
const woNeedsExportAck = computed(() => {
  const w = wo.value; if (!w || w.status !== 'confirmed' || w.riskAckSaved) return false
  return !w.risk || w.risk.ack_required === true || w.risk.assessment_status !== 'complete'
})
const woCanConfirm = computed(() => !woDraftAckRequired.value || !!wo.value?.riskAck)
const woCanExport = computed(() => !woNeedsExportAck.value || !!wo.value?.exportAck)

async function loadWoHistory() {
  woHistoryLoading.value = true
  try {
    const qs = new URLSearchParams()
    if (woHistoryStatus.value) qs.set('status', woHistoryStatus.value)
    qs.set('limit', '20')
    const data = await apiRequest(`/api/workorders/drafts?${qs.toString()}`)
    woHistory.value = data.drafts || []
  } catch (err) { ElMessage.error(err.message) }
  finally { woHistoryLoading.value = false }
}

async function loadWoHistoryItem(row) {
  if (!(await confirmUnsavedWoChanges())) return
  woLoadId.value = row.draft_id
  await loadWoDraftById(true)
}

async function generateWoDraft() {
  const text = woText.value.trim()
  if (!text) { ElMessage.warning('请先粘贴报修文本'); return }
  woLoading.value = true
  try {
    const data = await apiPost('/api/workorders/draft', { source_text: text })
    applyWoDraft(data)
    woOriginalText.value = text
    ElMessage.success(`已生成草稿 #${data.draft_id}`)
    await loadWoHistory()
  } catch (err) { ElMessage.error(err.message) }
  finally { woLoading.value = false }
}

async function loadWoDraftById(skipConfirm = false) {
  const id = Number(woLoadId.value)
  if (!Number.isInteger(id) || id <= 0) { ElMessage.warning('请输入有效的草稿 ID'); return }
  if (skipConfirm !== true && !(await confirmUnsavedWoChanges())) return
  woLoading.value = true
  try {
    const data = await apiPost('/api/workorders/load', { draft_id: id })
    applyWoDraft(data)
    woText.value = data.source_text || woText.value
    woOriginalText.value = woText.value
    ElMessage.success(`已加载草稿 #${id}`)
  } catch (err) { ElMessage.error(err.message) }
  finally { woLoading.value = false }
}

function collectWoEdits() {
  const edits = {}; const w = wo.value
  const cur = { category_major: w.category.fault_class ?? null, severity: w.category.severity ?? null,
    ...Object.fromEntries(WO_FIELD_KEYS.map((k) => {
      const v = (w.fields[k] || {}).value
      return [k, typeof v === 'string' ? (v.trim() || null) : (v ?? null)]
    })) }
  for (const [k, v] of Object.entries(cur)) {
    if (v !== (w.original[k] ?? null)) edits[k] = v
  }
  return edits
}

async function confirmWoDraft() {
  const w = wo.value
  try {
    await ElMessageBox.confirm('确认后草稿将固化不可修改，确认继续？', '人工确认', { confirmButtonText: '确认无误', cancelButtonText: '再看看', type: 'warning' })
  } catch { return }
  woActing.value = true
  try {
    const data = await apiPost('/api/workorders/confirm', { draft_id: w.draftId, edited_fields: collectWoEdits(), risk_acknowledged: w.riskAck === true, client_req_id: `wo-${w.draftId}-${Date.now()}` })
    w.status = data.status; w.changes = data.changes
    w.category = { ...data.confirmed.category }; w.fields = JSON.parse(JSON.stringify(data.confirmed.fields))
    w.missing = data.confirmed.missing; w.risk = data.confirmed.risk || w.risk
    w.riskAckSaved = !!(data.confirmed.risk_ack && data.confirmed.risk_ack.acknowledged)
    w.riskAckRecord = data.confirmed.risk_ack || null
    ElMessage.success(`已确认草稿 #${w.draftId}`)
    await loadWoHistory()
  } catch (err) { ElMessage.error(err.message) }
  finally { woActing.value = false }
}

async function exportWoDraft() {
  const w = wo.value; woActing.value = true
  try {
    const data = await apiPost('/api/workorders/export', { draft_id: w.draftId, risk_acknowledged: w.exportAck === true })
    w.status = 'exported'; w.exportPayload = data.export_payload
    if (data.export_payload && data.export_payload.risk_ack) {
      w.riskAckRecord = data.export_payload.risk_ack; w.riskAckSaved = data.export_payload.risk_ack.acknowledged === true
    }
    ElMessage.success(`已导出：${data.export_payload.wo_no}`)
    await loadWoHistory()
  } catch (err) { ElMessage.error(err.message) }
  finally { woActing.value = false }
}

function downloadWoJson() {
  const p = wo.value.exportPayload; if (!p) return
  const blob = new Blob([JSON.stringify(p, null, 2)], { type: 'application/json' })
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `${p.wo_no}.json`; a.click(); URL.revokeObjectURL(a.href)
}

async function pushWoDraft() {
  const w = wo.value
  try { await ElMessageBox.confirm('确认推送到外部工单系统？', '推送', { confirmButtonText: '推送', cancelButtonText: '取消', type: 'info' }) } catch { return }
  woActing.value = true
  try {
    const data = await apiPost('/api/workorders/push', { draft_id: w.draftId })
    w.status = data.status; w.externalTicketId = data.external_ticket_id
    ElMessage.success(`已推送：${data.external_ticket_id}`)
    await loadWoHistory()
  } catch (err) { ElMessage.error(err.message) }
  finally { woActing.value = false }
}

async function discardWoDraft() {
  try { await ElMessageBox.confirm('放弃后不可恢复，确定放弃？', '放弃草稿', { confirmButtonText: '放弃', cancelButtonText: '取消', type: 'warning' }) } catch { return }
  woActing.value = true
  try {
    const data = await apiPost('/api/workorders/discard', { draft_id: wo.value.draftId })
    wo.value.status = data.status; ElMessage.success('草稿已放弃')
    await loadWoHistory()
  } catch (err) { ElMessage.error(err.message) }
  finally { woActing.value = false }
}

// ====================================================================
// 模块 C：知识库治理 + 文档上传
// ====================================================================
const GOV_TYPE_LABELS = { expired: '过期', duplicate: '重复', conflict: '冲突', missing: '缺失' }
const GOV_STATUS_LABELS = { open: '待处理', processing: '处理中', done: '已完成' }
const govIssues = ref([]); const govLoading = ref(false); const govScanning = ref(false)
const govFilter = reactive({ type: '', status: '' })

function govQuery() {
  const p = new URLSearchParams()
  if (govFilter.type) p.set('type', govFilter.type)
  if (govFilter.status) p.set('status', govFilter.status)
  return p.toString()
}

async function runGovScan() {
  govScanning.value = true
  try {
    const data = await apiPost('/api/governance/scan', { types: ['expired', 'duplicate', 'conflict', 'missing'] })
    ElMessage.success(`检测完成：发现 ${data.found} 条`)
    await loadGovIssues()
  } catch (err) { ElMessage.error(err.message) }
  finally { govScanning.value = false }
}

async function loadGovIssues() {
  govLoading.value = true
  try {
    const data = await apiRequest(`/api/governance/issues?${govQuery()}`)
    govIssues.value = data.issues || []
  } catch (err) { ElMessage.error(err.message) }
  finally { govLoading.value = false }
}

async function handleGovIssue(issue, action) {
  try {
    const data = await apiPost(`/api/governance/issues/${issue.issue_id}/handle`, { action })
    Object.assign(issue, data.issue)
    ElMessage.success(action === 'start' ? '已开始处理' : '已完成处理')
  } catch (err) { ElMessage.error(err.message) }
}

async function downloadGovExport() {
  try {
    const data = await apiRequest(`/api/governance/issues/export?${govQuery()}`)
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob)
    a.download = `governance_issues_${String(data.exported_at || '').replace(/[: ]/g, '-')}.json`; a.click(); URL.revokeObjectURL(a.href)
    ElMessage.success(`已导出 ${data.count} 条`)
  } catch (err) { ElMessage.error(err.message) }
}

// --- 文档上传 ---
const uploadRef = ref(null)
const uploadFileList = ref([])
const uploadForm = reactive({ file: null, title: '', source: '', license: '', rev: '' })
const uploading = ref(false); const uploadResult = ref(null); const uploadError = ref('')

function onFileChange(file) { uploadForm.file = file && file.raw ? file.raw : null }

async function submitUpload() {
  if (!uploadForm.file) { ElMessage.warning('请先选择 .pdf 或 .docx 文件'); return }
  if (!uploadForm.title.trim() || !uploadForm.source.trim() || !uploadForm.license.trim() || !uploadForm.rev.trim()) {
    ElMessage.warning('title / source / license / rev 四项均为必填'); return
  }
  const title = uploadForm.title.trim()
  uploading.value = true; uploadResult.value = null; uploadError.value = ''
  try {
    const fd = new FormData()
    fd.append('file', uploadForm.file); fd.append('title', title)
    fd.append('source', uploadForm.source.trim()); fd.append('license', uploadForm.license.trim())
    fd.append('rev', uploadForm.rev.trim())
    const data = await apiRequest('/api/documents/upload', { method: 'POST', body: fd, isForm: true })
    uploadResult.value = { ...data, title }
    uploadFileList.value = []
    if (uploadRef.value && uploadRef.value.clearFiles) uploadRef.value.clearFiles()
    uploadForm.file = null
    uploadForm.title = ''
    uploadForm.source = ''
    uploadForm.license = ''
    uploadForm.rev = ''
    ElMessage.success('文档上传成功')
  } catch (err) { uploadError.value = err.message }
  finally { uploading.value = false }
}

// ====== onMounted 恢复所有状态 ======
async function _bootstrapSession() {
  _restoreUser()
  authToken.value = localStorage.getItem(LS.token) || ''
  if (!authToken.value) {
    currentUser.value = null
    _clearLegacyGlobalCache()
    return
  }
  try {
    const data = await apiRequest('/api/auth/me')
    const u = (data && data.user) || {}
    currentUser.value = {
      id: u.id,
      username: u.username,
      role: u.role,
      avatar: (u.username || '?')[0].toUpperCase(),
    }
    _persistUser()
    _loadUserCache(currentUser.value.id)
  } catch (e) {
    // NOT_AUTHORIZED 已由 apiRequest 清空会话并提示；网络异常保留本地登录态
    if (!authToken.value) currentUser.value = null
    else if (currentUser.value) _loadUserCache(currentUser.value.id)
  }
}

onMounted(async () => {
  await _bootstrapSession()
  if (currentUser.value) {
    await restoreHandoffs()
    loadGovIssues()
  }
})
</script>

<template>
  <!-- ============ 未登录：登录页 ============ -->
  <div v-if="!currentUser" class="login-page">
    <div class="login-card">
      <h1>MedTech Copilot</h1>
      <p class="login-subtitle">医疗器械售后智能服务工作台</p>
      <el-form label-position="top" @submit.prevent class="login-form" autocomplete="off">
        <el-form-item label="用户名">
          <el-input v-model="loginForm.username" placeholder="请输入用户名" autocomplete="off" name="mtp-login-user" @keyup.enter="doLogin" />
        </el-form-item>
        <el-form-item label="密码">
          <el-input v-model="loginForm.password" type="password" placeholder="请输入密码" show-password autocomplete="new-password" name="mtp-login-pass" @keyup.enter="doLogin" />
        </el-form-item>
        <el-button type="primary" class="login-btn" :loading="loggingIn" :disabled="loggingIn" @click="doLogin">登录</el-button>
      </el-form>
    </div>
  </div>

  <!-- ============ 已登录：主页面 ============ -->
  <div v-else class="page">
    <!-- 顶部 Header（参考 DataPilot 风格）-->
    <header class="page-header">
      <div class="header-left">
        <h1 class="brand">MedTech Copilot</h1>
        <el-tabs v-model="activeTab" class="nav-tabs">
          <el-tab-pane name="chat">
            <template #label><span class="nav-label">💬 智能问答</span></template>
          </el-tab-pane>
          <el-tab-pane name="workorder">
            <template #label><span class="nav-label">📋 工单草稿</span></template>
          </el-tab-pane>
          <el-tab-pane name="knowledge">
            <template #label><span class="nav-label">🔧 知识库管理</span></template>
          </el-tab-pane>
          <el-tab-pane v-if="currentUser.role === 'admin'" name="users">
            <template #label><span class="nav-label">🔐 账号管理</span></template>
          </el-tab-pane>
        </el-tabs>
      </div>
      <div class="header-right">
        <el-dropdown trigger="click">
          <span class="user-trigger">
            <el-avatar :size="28" class="avatar">{{ currentUser.avatar || currentUser.username[0] }}</el-avatar>
            <span class="username">{{ currentUser.username }}</span>
            <el-tag size="small" type="info" effect="plain">{{ roleLabel(currentUser.role) }}</el-tag>
            <span class="caret">▾</span>
          </span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item @click="openChangePwd">修改我的密码</el-dropdown-item>
              <el-dropdown-item divided @click="doLogout">退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </header>

    <!-- ============ Tab: 智能问答 ============ -->
    <div v-if="activeTab === 'chat'" class="tab-content">
      <!-- 提问区 -->
      <el-card shadow="never" class="section">
        <el-form label-position="top" @submit.prevent>
          <el-form-item label="问题">
            <el-input v-model="question" type="textarea" :rows="3"
              placeholder="请输入医疗器械售后相关问题，例如：呼吸机氧浓度报警的处理流程是什么？" :disabled="querying" />
          </el-form-item>
          <el-form-item label="设备软件版本（可选）">
            <el-input v-model="swVersion" placeholder="如 Rev.C" style="max-width: 320px" :disabled="querying" />
          </el-form-item>
          <el-button type="primary" :loading="querying" :disabled="querying" @click="submitQuestion">
            {{ querying ? '正在检索并生成…' : '提交问题' }}
          </el-button>
        </el-form>
      </el-card>

      <!-- 空状态 -->
      <div v-if="!messages.length" class="empty-hint">
        👋 还没有提问记录，试试问：呼吸机氧浓度报警怎么处理？
      </div>

      <!-- 回答卡列表（最新在顶部，历史在下方）-->
      <div v-for="(item, idx) in messages" :key="item.runId" class="message-card-wrap">
        <!-- 历史问题：标题行可点击展开/收起 -->
        <div v-if="idx > 0" class="history-header" @click="toggleHistory(item.runId)">
          <el-tag v-if="item.state === 'S-06'" size="small" type="success">✅ 回答成功</el-tag>
          <el-tag v-else-if="item.state === 'S-08'" size="small" type="warning">⚠ 拒答</el-tag>
          <el-tag v-else-if="item.state === 'S-07'" size="small" type="danger">❌ 失败</el-tag>
          <span class="collapse-question">{{ item.question }}</span>
          <span class="expand-caret">{{ expandedHistory[item.runId] ? '收起' : '展开' }}</span>
        </div>
        <!-- 最新回答卡（idx === 0）或 历史已展开 -->
        <el-card v-if="idx === 0 || expandedHistory[item.runId]" shadow="never" class="section answer-card">
          <template #header>
            <div class="section-title">
              <span>回答</span>
              <el-tag v-if="item.state === 'S-06'" size="small" type="success">✅ 回答成功</el-tag>
              <el-tag v-else-if="item.state === 'S-08'" size="small" type="warning">⚠ 拒答</el-tag>
              <el-tag v-else-if="item.state === 'S-07'" size="small" type="danger">❌ 生成失败</el-tag>
              <el-tag v-else size="small" type="info">{{ item.state }}</el-tag>
            </div>
          </template>

          <div class="question-line">
            <span class="label">提问：</span>{{ item.question }}
            <span v-if="item.swVersion" class="sw-version">（软件版本：{{ item.swVersion }}）</span>
          </div>

          <!-- 回答正文 -->
          <template v-if="item.state === 'S-06'">
            <div class="answer-body">{{ item.answer }}</div>
            <div class="notice-line">
              <el-tag v-if="item.aiNotice" size="small" type="warning" effect="plain">{{ item.aiNotice }}</el-tag>
            </div>
            <!-- 引用资料（默认收起，点头部展开）-->
            <div v-if="item.citations.length" class="citations">
              <div class="citations-title">引用资料（{{ item.citations.length }}条）
                <el-button link type="primary" size="small" @click="Object.keys(item.expanded).forEach(k => item.expanded[k] = !item.expanded[k])">
                  {{ Object.values(item.expanded).every(v => v) ? '全部收起' : '全部展开' }}
                </el-button>
              </div>
              <div v-for="(c, cidx) in item.citations" :key="cidx" class="citation-item">
                <span class="citation-head" @click="item.expanded[cidx] = !item.expanded[cidx]">
                  《{{ c.doc }}》{{ c.rev }}
                  <template v-if="c.clause_id">
                    <el-tag size="small" type="primary" effect="plain">§{{ c.clause_id }}</el-tag>
                  </template>
                  <template v-if="c.page !== null && c.page !== undefined">第{{ c.page }}页</template>
                  <template v-else>
                    <span>{{ c.loc }}</span>
                    <el-tag size="small" type="info">标题级定位</el-tag>
                  </template>
                  <el-button link type="primary" size="small">
                    {{ item.expanded[cidx] ? '收起摘录' : '展开摘录' }}
                  </el-button>
                </span>
                <div v-show="item.expanded[cidx]" class="excerpt">{{ c.excerpt }}</div>
              </div>
            </div>

            <!-- 人工确认栏 -->
            <el-divider />
            <div class="confirm-bar">
              <div class="confirm-title">
                人工确认
                <el-tag v-if="item.confirmStatus === 'confirmed'" size="small" type="success">✅ 已确认</el-tag>
                <el-tag v-else-if="item.confirmStatus === 'returned'" size="small" type="danger">↩ 已退回</el-tag>
              </div>
              <div class="confirm-actions">
                <el-input v-model="item.note" placeholder="备注（可选）" style="max-width: 260px" :disabled="item.confirmStatus !== 'none'" />
                <el-button type="success" :loading="item.confirming" :disabled="item.confirmStatus !== 'none'" @click="submitConfirm(item, 'confirm')">确认无误</el-button>
                <el-button type="warning" :loading="item.confirming" :disabled="item.confirmStatus !== 'none'" @click="submitConfirm(item, 'return')">退回修改</el-button>
                <el-tooltip :disabled="item.confirmStatus === 'confirmed'" content="人工确认后方可复制外发" placement="top">
                  <span>
                    <el-button type="primary" :disabled="item.confirmStatus !== 'confirmed'" @click="copyAnswer(item)">复制回答</el-button>
                  </span>
                </el-tooltip>
                <el-button :loading="item.handingOff" @click="submitHandoff(item)">转人工</el-button>
              </div>
            </div>
          </template>

          <!-- 拒答/失败 -->
          <template v-else>
            <el-alert :title="item.state === 'S-08' ? '本次提问被拒答' : '回答生成失败'" type="warning" :closable="false" show-icon />
            <div class="refusal-line"><span class="label">原因：</span>{{ item.refusalReason || '（后端未返回具体原因）' }}</div>
            <div class="confirm-actions"><el-button :loading="item.handingOff" @click="submitHandoff(item)">转人工</el-button></div>
          </template>

          <!-- 交接单（形态 A：可编辑 / 保存 / 标记已处理 / 复制） -->
          <template v-if="item.handoffRecord">
            <el-divider />
            <el-card shadow="never" class="handoff-card">
              <template #header>
                <div class="section-title handoff-header">
                  <span class="handoff-title">
                    转人工交接单
                    <span v-if="item.handoffRecord.handoffId" class="handoff-id">#H-{{ item.handoffRecord.handoffId }}</span>
                  </span>
                  <el-tag v-if="item.handoffRecord.missing" size="small" type="danger">交接单已失效</el-tag>
                  <el-tag v-else-if="item.handoffRecord.legacy" size="small" type="info">旧记录（只读）</el-tag>
                  <el-tag v-else-if="item.handoffRecord.status === 'processed'" size="small" type="success">已处理</el-tag>
                  <el-tag v-else size="small" type="warning">已生成交接单</el-tag>
                  <span v-if="item.handoffRecord.status === 'processed'" class="handoff-meta-inline">
                    处理人：{{ item.handoffRecord.processedBy || '—' }} · {{ fmtLocalTime(item.handoffRecord.processedAt) }}
                  </span>
                  <div class="handoff-actions">
                    <template v-if="item.handoffRecord.handoffId && !_handoffReadonly(item.handoffRecord)">
                      <el-button size="small" :loading="item.handoffRecord.saving" @click="saveHandoff(item)">保存修改</el-button>
                      <el-button size="small" type="warning" :loading="item.handoffRecord.processing" @click="processHandoff(item)">标记已处理</el-button>
                    </template>
                    <el-button size="small" type="primary" @click="copyHandoff(item)">复制交接单</el-button>
                  </div>
                </div>
              </template>

              <el-alert v-if="item.handoffRecord.missing" type="error" :closable="false" show-icon
                title="交接单不存在或已失效，以下为本地保存的旧内容（只读）" style="margin-bottom:8px" />

              <!-- 旧记录只读展示 -->
              <el-descriptions v-if="!item.handoffRecord.handoffId" :column="1" border size="small">
                <el-descriptions-item label="问题原文">{{ item.handoffRecord.question }}</el-descriptions-item>
                <el-descriptions-item label="系统结论">{{ item.handoffRecord.conclusion }}</el-descriptions-item>
                <el-descriptions-item label="转人工原因">{{ item.handoffRecord.reason }}</el-descriptions-item>
                <el-descriptions-item label="创建时间">{{ fmtLocalTime(item.handoffRecord.createdAt || item.handoffRecord.created_at) }}</el-descriptions-item>
              </el-descriptions>

              <!-- 可编辑交接单 -->
              <el-form v-else label-position="top" class="handoff-form" @submit.prevent>
                <el-form-item label="问题原文">
                  <el-input v-model="item.handoffRecord.question" type="textarea" :rows="2"
                    :disabled="_handoffReadonly(item.handoffRecord)"
                    @input="item.handoffRecord.dirty = true" />
                </el-form-item>
                <el-form-item label="系统结论">
                  <el-input v-model="item.handoffRecord.conclusion" type="textarea" :rows="3"
                    :disabled="_handoffReadonly(item.handoffRecord)"
                    @input="item.handoffRecord.dirty = true" />
                </el-form-item>
                <el-form-item label="转人工原因">
                  <el-input v-model="item.handoffRecord.reason" type="textarea" :rows="2"
                    :disabled="_handoffReadonly(item.handoffRecord)"
                    @input="item.handoffRecord.dirty = true" />
                </el-form-item>
                <el-form-item label="补充说明（人工填写）">
                  <el-input v-model="item.handoffRecord.extraNote" type="textarea" :rows="3"
                    placeholder="可补充现场信息、已联系人员、处理进展等"
                    :disabled="_handoffReadonly(item.handoffRecord)"
                    @input="item.handoffRecord.dirty = true" />
                </el-form-item>
                <div class="handoff-meta">
                  创建时间：{{ fmtLocalTime(item.handoffRecord.createdAt) }}
                  <span v-if="item.handoffRecord.updatedAt"> · 最近保存：{{ fmtLocalTime(item.handoffRecord.updatedAt) }}</span>
                  <span v-if="item.handoffRecord.dirty" class="handoff-dirty"> · 有未保存修改</span>
                </div>
                <div v-if="item.handoffRecord.status === 'processed'" class="handoff-meta">
                  已处理（只读）· 处理人：{{ item.handoffRecord.processedBy || '—' }} · 处理时间：{{ fmtLocalTime(item.handoffRecord.processedAt) }}
                </div>
              </el-form>
            </el-card>
          </template>
        </el-card>
      </div>
    </div>

    <!-- ============ Tab: 工单草稿 ============ -->
    <div v-if="activeTab === 'workorder'" class="tab-content">
      <el-card shadow="never" class="section">
        <template #header>
          <div class="section-title">
            <span>📋 工单草稿</span>
            <template v-if="wo">
              <el-tag :type="wo.status === 'pushed' || wo.status === 'exported' ? 'success' : wo.status === 'confirmed' ? 'success' : wo.status === 'discarded' ? 'info' : 'warning'" size="small">
                {{ { draft: '⏳ 待人工确认', confirmed: '✅ 已人工确认', exported: '📦 已导出', pushed: '🚀 已推送', discarded: '🗑 已放弃' }[wo.status] || wo.status }}
              </el-tag>
              <span class="draft-id-badge">草稿 #{{ wo.draftId }}</span>
            </template>
          </div>
        </template>
        <el-form label-position="top" @submit.prevent>
          <el-form-item label="报修文本">
            <el-input v-model="woText" type="textarea" :rows="3" :disabled="woLoading"
              placeholder="例如：客户报修 H1000，上周五发现氧浓度报警 E02，SN20240501234，联系张工 138****6721。" />
          </el-form-item>
          <div class="wo-form-row">
            <el-button type="primary" :loading="woLoading" :disabled="woLoading" @click="generateWoDraft">
              {{ woLoading ? 'AI 整理中…' : '生成草稿' }}
            </el-button>
            <el-tag size="small" type="warning" effect="plain">AI 生成，需人工核对</el-tag>
            <span class="wo-load-divider">|</span>
            <el-input-number v-model="woLoadId" :min="1" :precision="0" :controls="false" placeholder="草稿ID" style="width: 110px" />
            <el-button :loading="woLoading" @click="loadWoDraftById">按 ID 加载</el-button>
          </div>
        </el-form>
      </el-card>

      <!-- 分类 + 缺失信息（位于草稿历史之上） -->
      <el-card v-if="wo" shadow="never" class="section">
        <template #header>
          <div class="wo-category-header">
            <span>🔍 分类与缺失信息</span>
            <div class="wo-cat-status">
              <el-alert v-if="wo.missing.length" type="warning" :closable="false" show-icon :title="`⚠ 缺失：${wo.missing.map(k => WO_FIELD_LABELS[k] || k).join('、')}`" />
              <el-alert v-else type="success" :closable="false" show-icon title="字段完整" />
            </div>
          </div>
        </template>
        <div class="wo-category-row">
          <div class="wo-cat-item">
            <div class="wo-cat-label">现象大类</div>
            <el-select v-model="wo.category.fault_class" :disabled="wo.status !== 'draft'" style="width: 200px">
              <el-option v-for="c in WO_FAULT_CLASSES" :key="c" :label="c" :value="c" />
            </el-select>
            <el-tag v-if="wo.category.confidence === 'low'" size="small" type="warning">待人工确认</el-tag>
          </div>
          <div class="wo-cat-item">
            <div class="wo-cat-label">严重程度</div>
            <el-select v-model="wo.category.severity" :disabled="wo.status !== 'draft'" style="width: 200px">
              <el-option v-for="s in WO_SEVERITIES" :key="s" :label="s" :value="s" />
            </el-select>
          </div>
        </div>
        <div v-if="wo.questions.length" class="wo-questions">
          <div class="wo-q-title">追问建议</div>
          <div v-for="q in wo.questions" :key="q.field" class="wo-question">「{{ WO_FIELD_LABELS[q.field] || q.field }}」{{ q.suggestion }}</div>
        </div>
      </el-card>

      <!-- 草稿历史（仅当前登录用户 + 无归属历史草稿） -->
      <el-card shadow="never" class="section wo-history-card">
        <template #header>
          <div class="section-title wo-history-header">
            <span>🕘 草稿历史</span>
            <div class="wo-history-filters">
              <el-select v-model="woHistoryStatus" size="small" style="width: 170px" @change="loadWoHistory">
                <el-option label="全部（不含已放弃）" value="" />
                <el-option label="待人工确认" value="draft" />
                <el-option label="已确认" value="confirmed" />
                <el-option label="已导出" value="exported" />
                <el-option label="已推送" value="pushed" />
                <el-option label="已放弃" value="discarded" />
              </el-select>
              <el-button size="small" :loading="woHistoryLoading" @click="loadWoHistory">刷新</el-button>
            </div>
          </div>
        </template>
        <el-table v-loading="woHistoryLoading" :data="woHistory" border size="small"
          :row-class-name="({ row }) => (wo && wo.draftId === row.draft_id ? 'wo-history-active' : '')"
          empty-text="暂无历史草稿，先在上方粘贴报修文本生成一张">
          <el-table-column label="草稿 ID" width="110">
            <template #default="{ row }"><span class="history-draft-id">#{{ row.draft_id }}</span></template>
          </el-table-column>
          <el-table-column label="状态" width="120">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'discarded' ? 'info' : row.status === 'draft' ? 'warning' : 'success'">
                {{ WO_STATUS_LABELS[row.status] || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="创建时间" width="165">
            <template #default="{ row }">{{ fmtLocalTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="摘要" min-width="220">
            <template #default="{ row }">
              <div>{{ row.source_preview || '—' }}</div>
              <div v-if="!row.created_by" class="legacy-owner-tag">历史草稿（无归属）</div>
              <div v-else class="history-owner">创建人：{{ row.created_by }}</div>
            </template>
          </el-table-column>
          <el-table-column label="设备型号 / 故障现象" min-width="160">
            <template #default="{ row }">
              <span>{{ row.device_model || '—' }} / {{ row.fault_symptom || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="90" fixed="right">
            <template #default="{ row }">
              <el-button size="small" :loading="woLoading" @click="loadWoHistoryItem(row)">加载</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <template v-if="wo">
        <!-- 字段表 -->
        <el-card shadow="never" class="section core-fields-card">
          <template #header><span>📝 核心字段</span></template>
          <el-table :data="WO_FIELD_KEYS.map(k => ({ key: k, ...(wo.fields[k] || { value: null, confidence: 'missing' }) }))" size="small" border>
            <el-table-column label="字段" width="160" #default="{ row }">{{ WO_FIELD_LABELS[row.key] }}</el-table-column>
            <el-table-column label="值" #default="{ row }">
              <el-input v-model="wo.fields[row.key].value" :disabled="wo.status !== 'draft'"
                :placeholder="row.key === 'occurred_at' ? '请输入日期如 2026-12-12' : (row.value ? '' : '缺失，可补全')" size="small" />
            </el-table-column>
            <el-table-column label="置信" width="170" #default="{ row }">
              <el-tag v-if="row.confidence === 'missing'" size="small" type="info">缺失</el-tag>
              <el-tag v-else-if="row.confidence === 'low'" size="small" type="warning">待人工确认</el-tag>
              <el-tag v-else size="small" type="success">高</el-tag>
            </el-table-column>
          </el-table>
        </el-card>

        <!-- AE Notice + 风险 -->
        <el-alert v-if="wo.aeNotice" type="warning" :closable="false" show-icon style="margin-top:8px"
          title="提及不良事件：仅整理信息，判定与上报留人工" />
        <div v-if="wo.risk" class="wo-risk-box">
          <el-alert :type="wo.risk.risk_review_required || wo.risk.assessment_status !== 'complete' ? 'error' : 'info'" :closable="false" show-icon
            :title="wo.risk.assessment_status !== 'complete' ? '风险判断不完整' : wo.risk.risk_review_required ? '需要人工风险复核' : '风险信息'" />
          <div class="wo-risk-meta">
            <div>风险信号：{{ wo.risk.risk_signal || '未提供' }}</div>
            <div v-if="wo.risk.risk_evidence">原文证据：{{ wo.risk.risk_evidence }}</div>
            <div v-if="wo.risk.reasons && wo.risk.reasons.length">原因：{{ wo.risk.reasons.map(r => WO_RISK_REASON_LABELS[r] || r).join('、') }}</div>
          </div>
          <el-checkbox v-if="woDraftAckRequired" v-model="wo.riskAck">我已完成风险核对</el-checkbox>
          <el-checkbox v-if="woNeedsExportAck" v-model="wo.exportAck">补充核对后导出</el-checkbox>
          <el-tag v-if="wo.riskAckSaved" size="small" type="success" effect="plain">已完成核对</el-tag>
        </div>

        <!-- 操作栏 -->
        <el-card shadow="never" class="section">
          <template #header><span>✅ 操作</span></template>
          <div class="confirm-actions" style="flex-wrap:wrap">
            <el-button v-if="wo.status === 'draft'" type="success" :loading="woActing" :disabled="!woCanConfirm" @click="confirmWoDraft">确认（逐项核对后）</el-button>
            <el-button v-if="wo.status === 'draft'" type="warning" :loading="woActing" @click="discardWoDraft">放弃草稿</el-button>
            <el-tooltip :disabled="wo.status === 'confirmed'" content="人工确认后方可导出" placement="top">
              <span>
                <el-button type="primary" :disabled="wo.status !== 'confirmed' || !woCanExport" :loading="woActing" @click="exportWoDraft">导出 JSON</el-button>
              </span>
            </el-tooltip>
            <el-button v-if="wo.status === 'exported'" type="primary" @click="downloadWoJson">下载 {{ wo.exportPayload?.wo_no || 'WO.json' }}</el-button>
            <el-button v-if="wo.status === 'exported'" type="success" :loading="woActing" @click="pushWoDraft">推送到外部系统</el-button>
            <div v-if="wo.status === 'pushed'" style="color:#67c23a;font-size:13px">✅ 已推送，外部工单号：{{ wo.externalTicketId }}</div>
            <el-tag v-if="wo.status === 'discarded'" size="small" type="info">终态，不可操作</el-tag>
          </div>
          <div v-if="wo.changes && wo.changes.length" class="wo-changes">
            修改痕迹：<br />
            <div v-for="c in wo.changes" :key="c.field">· {{ WO_FIELD_LABELS[c.field] || c.field }}：{{ c.old ?? '（空）' }} → {{ c.new ?? '（空）' }}</div>
          </div>
        </el-card>
      </template>
    </div>

    <!-- ============ Tab: 知识库管理 ============ -->
    <div v-if="activeTab === 'knowledge'" class="tab-content">
      <el-card shadow="never" class="section">
        <template #header><span>🔧 知识库治理</span></template>
        <div class="gov-actions">
          <el-button size="small" type="primary" :loading="govScanning" @click="runGovScan">{{ govScanning ? '检测中…' : '运行检测' }}</el-button>
          <el-button size="small" @click="loadGovIssues">刷新清单</el-button>
          <el-button size="small" @click="downloadGovExport">导出 JSON</el-button>
        </div>
        <el-alert type="info" :closable="false" show-icon style="margin:8px 0"
          title="系统不自动修改知识库；处理动作只生成建议与留痕（BR-008）" />
        <div class="gov-filters">
          类型：
          <el-select v-model="govFilter.type" size="small" style="width:120px;margin-left:4px" @change="loadGovIssues">
            <el-option label="全部" value="" />
            <el-option label="过期" value="expired" />
            <el-option label="重复" value="duplicate" />
            <el-option label="冲突" value="conflict" />
            <el-option label="缺失" value="missing" />
          </el-select>
          状态：
          <el-select v-model="govFilter.status" size="small" style="width:120px;margin-left:8px" @change="loadGovIssues">
            <el-option label="全部" value="" />
            <el-option label="待处理" value="open" />
            <el-option label="处理中" value="processing" />
            <el-option label="已完成" value="done" />
          </el-select>
        </div>
        <!-- 固定高度 + 滚动（Bug #9 修复）-->
        <el-table v-loading="govLoading" :data="govIssues" size="small" border height="340" style="margin-top:8px">
          <el-table-column label="类型" width="80" #default="{ row }"><el-tag size="small" type="warning">{{ GOV_TYPE_LABELS[row.type] }}</el-tag></el-table-column>
          <el-table-column label="涉及资料" width="160" prop="resource" />
          <el-table-column label="判定依据 / 建议动作" min-width="200" #default="{ row }">
            <div>{{ row.basis }}</div>
            <div style="color:#e6a23c;font-size:12px">建议：{{ row.suggestion }}</div>
          </el-table-column>
          <el-table-column label="状态" width="100" #default="{ row }">
            <el-tag size="small" :type="row.status === 'done' ? 'success' : row.status === 'processing' ? 'warning' : 'info'">{{ GOV_STATUS_LABELS[row.status] }}</el-tag>
          </el-table-column>
          <el-table-column label="操作" width="120" fixed="right" #default="{ row }">
            <el-button v-if="row.status === 'open'" size="small" @click="handleGovIssue(row, 'start')">开始处理</el-button>
            <el-button v-else-if="row.status === 'processing'" size="small" type="success" @click="handleGovIssue(row, 'done')">完成</el-button>
            <span v-else style="font-size:12px;color:#909399">{{ row.handler || '—' }}</span>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never" class="section">
        <template #header><span>📄 文档上传（.pdf / .docx）</span></template>
        <el-form label-position="top" @submit.prevent>
          <el-form-item label="文件">
            <el-upload ref="uploadRef" v-model:file-list="uploadFileList" :auto-upload="false" :limit="1" :on-change="onFileChange" :on-remove="() => uploadForm.file = null">
              <el-button>选择文件</el-button>
            </el-upload>
          </el-form-item>
          <el-row :gutter="12">
            <el-col :span="6"><el-form-item label="文档标题"><el-input v-model="uploadForm.title" /></el-form-item></el-col>
            <el-col :span="6"><el-form-item label="资料来源"><el-input v-model="uploadForm.source" /></el-form-item></el-col>
            <el-col :span="6"><el-form-item label="授权许可"><el-input v-model="uploadForm.license" /></el-form-item></el-col>
            <el-col :span="6"><el-form-item label="版本号"><el-input v-model="uploadForm.rev" /></el-form-item></el-col>
          </el-row>
          <el-button type="primary" :loading="uploading" :disabled="uploading" @click="submitUpload">{{ uploading ? '上传中…' : '上传文档' }}</el-button>
        </el-form>
        <el-alert v-if="uploadResult" type="success" :closable="false" show-icon style="margin-top:8px"
          :title="`上传成功：${uploadResult.title || '未命名文档'}（doc_id=${uploadResult.doc_id}，状态=${uploadResult.parse_status}）`" />
        <el-alert v-if="uploadError" type="error" :closable="false" show-icon style="margin-top:8px" :title="`上传失败：${uploadError}`" />
      </el-card>
    </div>

    <!-- ============ Tab: 账号管理（仅 admin） ============ -->
    <div v-if="activeTab === 'users' && currentUser.role === 'admin'" class="tab-content">
      <el-card shadow="never" class="section">
        <template #header>
          <div class="section-title users-header">
            <span>🔐 账号管理</span>
            <div class="users-actions">
              <el-button size="small" type="primary" @click="openCreateUser">新建账号</el-button>
              <el-button size="small" :loading="usersLoading" @click="loadUsers">刷新</el-button>
            </div>
          </div>
        </template>
        <el-table v-loading="usersLoading" :data="users" border size="small">
          <el-table-column label="用户名" prop="username" min-width="140" />
          <el-table-column label="角色" width="180">
            <template #default="{ row }">
              <el-select :model-value="row.role" size="small" :disabled="usersActing"
                @change="(val) => updateUserRole(row, val)">
                <el-option v-for="r in USER_ROLES" :key="r.value" :label="r.label" :value="r.value" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'active' ? 'success' : 'info'">
                {{ row.status === 'active' ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="待改密" width="90">
            <template #default="{ row }">{{ row.must_change_password ? '是' : '否' }}</template>
          </el-table-column>
          <el-table-column label="创建时间" width="170">
            <template #default="{ row }">{{ fmtLocalTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="220">
            <template #default="{ row }">
              <el-button size="small" :disabled="usersActing" @click="toggleUserStatus(row)">
                {{ row.status === 'active' ? '停用' : '启用' }}
              </el-button>
              <el-button size="small" :disabled="usersActing" @click="openResetPwd(row)">重置密码</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </div>

    <!-- 新建账号弹窗 -->
    <el-dialog v-model="createUserDialog.visible" title="新建账号" width="420px">
      <el-form label-position="top" @submit.prevent autocomplete="off">
        <el-form-item label="用户名（3–32 位，字母/数字/点/下划线/连字符）">
          <el-input v-model="createUserDialog.username" placeholder="如 engineer01" autocomplete="off" name="mtp-create-user" />
        </el-form-item>
        <el-form-item label="初始密码（至少 8 位）">
          <el-input v-model="createUserDialog.password" type="password" show-password autocomplete="new-password" name="mtp-create-pass" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="createUserDialog.role" style="width: 100%">
            <el-option v-for="r in USER_ROLES" :key="r.value" :label="r.label" :value="r.value" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createUserDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="usersActing" @click="submitCreateUser">创建</el-button>
      </template>
    </el-dialog>

    <!-- 重置密码弹窗 -->
    <el-dialog v-model="resetPwdDialog.visible" :title="`重置密码：${resetPwdDialog.username}`" width="420px">
      <el-form label-position="top" @submit.prevent autocomplete="off">
        <el-form-item label="新密码（至少 8 位）">
          <el-input v-model="resetPwdDialog.newPassword" type="password" show-password autocomplete="new-password" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="resetPwdDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="usersActing" @click="submitResetPwd">重置</el-button>
      </template>
    </el-dialog>

    <!-- 修改我的密码弹窗 -->
    <el-dialog v-model="changePwdDialog.visible" title="修改我的密码" width="420px">
      <el-form label-position="top" @submit.prevent autocomplete="off">
        <el-form-item label="原密码">
          <el-input v-model="changePwdDialog.oldPassword" type="password" show-password autocomplete="off" />
        </el-form-item>
        <el-form-item label="新密码（至少 8 位）">
          <el-input v-model="changePwdDialog.newPassword" type="password" show-password autocomplete="new-password" />
        </el-form-item>
        <el-form-item label="确认新密码">
          <el-input v-model="changePwdDialog.confirmPassword" type="password" show-password autocomplete="new-password" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="changePwdDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="changePwdSubmitting" @click="submitChangePwd">确认修改</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* ===== 登录页 ===== */
.login-page { min-height: 100vh; display: flex; align-items: center; justify-content: center; background: #f5f7fa; }
.login-card { width: 360px; padding: 32px; background: #fff; border-radius: 8px; box-shadow: 0 2px 12px rgba(0,0,0,0.08); }
.login-card h1 { margin: 0 0 4px; font-size: 20px; }
.login-subtitle { color: #909399; margin: 0 0 20px; font-size: 13px; }
.login-btn { width: 100%; margin-top: 8px; }
.login-hint { text-align: center; color: #909399; font-size: 12px; margin-top: 12px; }

/* ===== 主页面 ===== */
.page { max-width: 1200px; margin: 0 auto; padding: 16px; }
.page-header { display: flex; align-items: center; justify-content: space-between; padding-bottom: 12px; border-bottom: 1px solid #ebeef5; margin-bottom: 16px; }
.header-left { display: flex; align-items: center; gap: 24px; }
.brand { font-size: 18px; margin: 0; font-weight: 600; }
.nav-tabs { margin: 0; }
.nav-tabs :deep(.el-tabs__item) { padding: 0 16px; font-size: 14px; }
.header-right { display: flex; align-items: center; }
.user-trigger { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; padding: 4px 8px; border-radius: 4px; }
.user-trigger:hover { background: #f5f7fa; }
.username { font-size: 14px; }
.caret { color: #909399; font-size: 12px; }
.avatar { background: #409eff; color: #fff; font-weight: 600; }

.tab-content { }

/* ===== 消息卡片 ===== */
.empty-hint { text-align: center; padding: 48px 16px; color: #909399; font-size: 14px; }
.message-card-wrap { margin-bottom: 4px; }
.history-header { display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: #fafbfc; border: 1px solid #ebeef5; border-radius: 4px; cursor: pointer; font-size: 13px; margin-bottom: 4px; }
.history-header:hover { background: #f0f2f5; }
.collapse-question { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #303133; }
.expand-caret { color: #909399; font-size: 12px; }

.section { margin-bottom: 16px; }
.section-title { display: flex; align-items: center; gap: 8px; font-weight: 600; }
.answer-card { margin-bottom: 12px; }

.question-line { margin-bottom: 8px; }
.label { color: #606266; font-weight: 600; }
.sw-version { color: #909399; font-size: 12px; }

.answer-body { white-space: pre-wrap; line-height: 1.7; margin: 8px 0; }
.notice-line { margin: 8px 0; }

.citations { margin-top: 12px; }
.citations-title { font-weight: 600; margin-bottom: 6px; display: flex; align-items: center; gap: 8px; }
.citation-item { margin-bottom: 4px; }
.citation-head { cursor: pointer; display: inline-flex; align-items: center; gap: 6px; font-size: 13px; }
.excerpt { margin: 4px 0 4px 16px; padding: 8px; background: #f5f7fa; border-radius: 4px; white-space: pre-wrap; font-size: 13px; }

.refusal-line { margin: 12px 0; }

.confirm-bar { background: #f5f7fa; border-radius: 4px; padding: 12px; }
.confirm-title { font-weight: 600; display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.confirm-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

.handoff-card { background: #ecf5ff; }
.handoff-header { flex-wrap: wrap; width: 100%; }
.handoff-title { display: inline-flex; align-items: center; gap: 6px; }
.handoff-id { font-family: monospace; font-size: 14px; color: #409eff; }
.handoff-actions { display: flex; align-items: center; gap: 8px; margin-left: auto; }
.handoff-meta { font-size: 12px; color: #909399; margin-top: 4px; }
.handoff-meta-inline { font-size: 12px; color: #909399; }
.handoff-dirty { color: #e6a23c; }
.handoff-form :deep(.el-form-item) { margin-bottom: 10px; }

/* ===== 工单草稿 ===== */
.draft-id-badge { font-size: 16px; font-weight: 700; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; color: #409eff; background: #ecf5ff; border: 1px solid #d9ecff; border-radius: 4px; padding: 2px 10px; }
.wo-form-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.wo-load-divider { color: #dcdfe6; margin: 0 4px; }
.wo-category-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; width: 100%; }
.wo-category-row { display: flex; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.wo-cat-item { display: flex; flex-direction: column; gap: 6px; }
.wo-cat-item :deep(.el-select) { height: 32px; }
.wo-cat-item :deep(.el-select__wrapper) { min-height: 32px; }
.wo-cat-item .el-tag { align-self: flex-start; }
.wo-cat-label { font-size: 13px; color: #606266; line-height: 20px; }
.wo-cat-status { margin-left: auto; flex: 0 0 auto; max-width: 360px; min-width: 0; }
.wo-cat-status :deep(.el-alert) { width: auto; padding: 4px 10px; }
.wo-cat-status :deep(.el-alert__content) { padding: 0; }
.wo-cat-status :deep(.el-alert__title) { font-size: 13px; line-height: 18px; }
@media (min-width: 760px) { .wo-category-row { flex-wrap: nowrap; } }
.wo-questions { margin-top: 12px; }
.wo-q-title { font-weight: 600; font-size: 13px; margin-bottom: 4px; }
.wo-question { font-size: 13px; color: #606266; padding-left: 8px; border-left: 3px solid #e6a23c; margin: 4px 0; }
.wo-history-header { justify-content: space-between; width: 100%; }
.wo-history-filters { display: flex; gap: 8px; align-items: center; }
.history-draft-id { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 15px; font-weight: 700; color: #409eff; }
.history-owner { font-size: 12px; color: #909399; margin-top: 2px; }
.legacy-owner-tag { font-size: 12px; color: #e6a23c; margin-top: 2px; }
.wo-history-card :deep(.el-table__row.wo-history-active) td.el-table__cell { background: #ecf5ff !important; }
.core-fields-card :deep(.el-card__header) { font-size: 16px; }
.core-fields-card .section-title { font-size: 16px; }
.core-fields-card :deep(.el-table) { font-size: 16px; }
.core-fields-card :deep(.el-table th.el-table__cell) { font-size: 16px; }
.core-fields-card :deep(.el-table .cell) { font-size: 16px; }
.core-fields-card :deep(.el-input__inner) { font-size: 16px; }
.wo-risk-box { margin-top: 10px; padding: 10px 12px; border: 1px solid #fbc4c4; border-radius: 4px; background: #fef0f0; }
.wo-risk-meta { display: flex; flex-direction: column; gap: 4px; margin: 8px 0; font-size: 13px; color: #606266; }
.wo-changes { margin-top: 12px; font-size: 13px; color: #606266; }

/* ===== 账号管理 ===== */
.users-header { justify-content: space-between; width: 100%; }
.users-actions { display: flex; gap: 8px; }

/* ===== 治理 ===== */
.gov-actions { display: flex; gap: 8px; align-items: center; }
.gov-filters { margin-top: 8px; font-size: 13px; color: #606266; display: flex; align-items: center; }
</style>
