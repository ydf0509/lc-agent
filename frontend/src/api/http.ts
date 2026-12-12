const BASE_URL = '/api'

export interface UsageSummaryRow {
  bucket: string
  model_id: string
  raw_model_id: string
  provider: string
  user_id?: string
  user?: string
  agent?: string
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  reasoning_tokens?: number
  calls: number
  cost: number | null
  // 该行里没配单价的模型名（后端归并后也会带上；金额为 — 时用它提示是哪个模型）
  unpriced_models?: string[]
}

export interface UsageTotals {
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  calls: number
  active_users: number
  session_count: number
  cost: number | null
  unpriced_models?: string[]
}

export interface UsageSessionRow {
  session_id: string
  title: string
  user_id: string
  username: string
  agent_id: string
  agent_name: string
  model_id: string
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  calls: number
  cost: number | null
  unpriced_models?: string[]
}

export interface UsageCallRow {
  ts: string | null
  model_id: string
  raw_model_id: string
  provider: string
  role: string
  source: string
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  reasoning_tokens: number
  duration_ms: number
  cost: number | null
}

export interface PriceRow {
  id: string
  model: string
  kind: string
  price_per_1m: number
  currency: string
  effective_from: string | null
  note: string
}

function getAuthHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = localStorage.getItem('token')
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }
  return headers
}

export async function fetchApi<T>(path: string, options?: RequestInit): Promise<T> {
  // headers 必须合并而非直接展开覆盖：调用方只传 Content-Type 时，
  // 直接 ...options 会把 Authorization 一起顶掉，导致后端 401
  const response = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers: { ...getAuthHeaders(), ...(options?.headers as Record<string, string> | undefined) },
  })
  if (response.status === 401) {
    localStorage.removeItem('token')
    window.dispatchEvent(new CustomEvent('auth:expired'))
    throw new Error('认证已过期，请重新登录')
  }
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      const body = await response.json()
      if (body?.detail) {
        detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
      }
    } catch {}
    throw new Error(detail)
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

function projectQuery(projectRoot?: string): string {
  return projectRoot ? `?project_root=${encodeURIComponent(projectRoot)}` : ''
}

function skillScopeQuery(projectRoot?: string, extraDirs?: string[]): string {
  const params: string[] = []
  if (projectRoot) params.push(`project_root=${encodeURIComponent(projectRoot)}`)
  for (const d of extraDirs || []) {
    if (d && d.trim()) params.push(`extra_dirs=${encodeURIComponent(d.trim())}`)
  }
  return params.length > 0 ? `?${params.join('&')}` : ''
}

export const api = {
  health: () => fetchApi<{ status: string; version: string; app_name?: string; config_loaded: boolean }>('/health'),

  getTools: () => fetchApi<{ name: string; group: string; group_description: string; description: string }[]>('/tools'),
  getToolGroups: () => fetchApi<{ id: string; description: string; tools: { name: string; description: string }[]; enabled: boolean }[]>('/tools/groups'),
  toggleToolGroup: (groupId: string) => fetchApi<{ id: string; enabled: boolean }>(`/tools/groups/${groupId}/toggle`, { method: 'POST' }),

  getModels: () => fetchApi<{ model_id: string; raw_model_id: string; provider: string; base_url: string; context_limit: number }[]>('/models'),

  // 手动压缩上下文（/compact）：keep 为空串=沿用配置；"all"=只留 1 条；数字=留最近 N 条
  // checkpoint_tokens_* 是 checkpoint 历史的估算值（不含 system/tools），仅供水位条压缩后做“预估·待更新”展示
  compactSession: (sessionId: string, keep?: string) =>
    fetchApi<{
      compacted: true
      summarized_count: number
      kept_count: number
      kept_user_count: number
      checkpoint_tokens_before: number | null
      checkpoint_tokens_after: number | null
    }>(
      `/sessions/${sessionId}/compact`,
      { method: 'POST', body: JSON.stringify({ keep: keep ?? '' }) },
    ),

  getMcpServers: (projectRoot?: string) => fetchApi<any[]>(`/mcp${projectQuery(projectRoot)}`),
  refreshMcpServers: (projectRoot?: string) => fetchApi<any[]>(`/mcp/refresh${projectQuery(projectRoot)}`, { method: 'POST' }),
  refreshMcpServer: (name: string, projectRoot?: string) => fetchApi<any>(`/mcp/${name}/refresh${projectQuery(projectRoot)}`, { method: 'POST' }),
  toggleMcpServer: (name: string, projectRoot?: string) => fetchApi<{ name: string; enabled: boolean }>(`/mcp/${name}/toggle${projectQuery(projectRoot)}`, { method: 'POST' }),

  // 项目模式文件树：一次列一层目录
  getProjectTree: (agentId: string, path: string = '') =>
    fetchApi<{
      project_root?: string
      git_branch?: string | null
      path?: string
      entries?: Array<{ name: string; path: string; type: 'dir' | 'file' }>
      error?: string
    }>(`/tools/project/tree?agent_id=${encodeURIComponent(agentId)}&path=${encodeURIComponent(path)}`),

  readFile: (path: string, maxLines: number = 500, agentId?: string) =>
    fetchApi<{
      file?: string
      lines?: string[]
      total_lines?: number
      truncated?: boolean
      binary?: boolean
      image?: boolean
      image_too_large?: boolean
      document?: boolean
      document_kind?: string
      document_too_large?: boolean
      data_url?: string
      size?: number
      mtime?: number
      newline?: 'lf' | 'crlf'
      has_bom?: boolean
      editable?: boolean
      readonly_reason?: string
      error?: string
    }>(
      `/tools/file/read?path=${encodeURIComponent(path)}&max_lines=${maxLines}${agentId ? `&agent_id=${encodeURIComponent(agentId)}` : ''}`,
    ),

  // 保存文件内容；mtime 为读取时的值，用于乐观锁检测并发修改
  saveFile: (
    agentId: string,
    path: string,
    content: string,
    options: { mtime: number; newline: 'lf' | 'crlf'; hasBom: boolean },
  ) => {
    const params = new URLSearchParams({ path, agent_id: agentId })
    return fetchApi<{ ok?: boolean; mtime?: number; conflict?: boolean; error?: string }>(
      `/tools/project/file/save?${params.toString()}`,
      {
        method: 'POST',
        body: JSON.stringify({
          content,
          mtime: options.mtime,
          newline: options.newline,
          has_bom: options.hasBom,
        }),
      },
    )
  },

  // 批量查询文件状态（mtime/size）。轮询它发现外部改动：来源无关，
  // Agent 脚本、VSCode、WPS 等任何写盘行为都能覆盖。
  // 绝对路径（可能跨项目）不传 agent_id，走后端系统工具白名单校验；
  // 项目内相对路径必须传 agent_id，按项目根解析。
  statFiles: (agentId: string | undefined, paths: string[]) => {
    const query = agentId ? `?agent_id=${encodeURIComponent(agentId)}` : ''
    return fetchApi<{
      files?: Array<{ path: string; exists: boolean; size?: number; mtime?: number; error?: string }>
      error?: string
    }>(`/tools/project/files/stat${query}`, {
      method: 'POST',
      body: JSON.stringify({ paths }),
    })
  },

  // 在项目内新建文件或文件夹；parentPath 为父目录（相对项目根，空串表示根）
  createProjectEntry: (agentId: string, parentPath: string, name: string, entryType: 'file' | 'dir') => {
    const params = new URLSearchParams({ path: parentPath, name, entry_type: entryType, agent_id: agentId })
    return fetchApi<{ ok?: boolean; name?: string; error?: string }>(
      `/tools/project/file/create?${params.toString()}`,
      { method: 'POST' },
    )
  },

  renameProjectEntry: (agentId: string, path: string, newName: string) => {
    const params = new URLSearchParams({ path, new_name: newName, agent_id: agentId })
    return fetchApi<{ ok?: boolean; name?: string; error?: string }>(
      `/tools/project/file/rename?${params.toString()}`,
      { method: 'POST' },
    )
  },

  deleteProjectEntry: (agentId: string, path: string) => {
    const params = new URLSearchParams({ path, agent_id: agentId })
    return fetchApi<{ ok?: boolean; error?: string }>(
      `/tools/project/file/delete?${params.toString()}`,
      { method: 'POST' },
    )
  },

  // 在整个项目目录内按文件内容搜索（grep）
  grepProjectFiles: (agentId: string, q: string, caseSensitive = false) =>
    fetchApi<{
      project_root?: string
      matches?: Array<{ path: string; name: string; line: number; text: string }>
      truncated?: boolean
      error?: string
    }>(
      `/tools/project/grep?agent_id=${encodeURIComponent(agentId)}&q=${encodeURIComponent(q)}&case_sensitive=${caseSensitive}`,
    ),

  // 在整个项目目录内按名称搜索（含未展开的目录）
  searchProjectFiles: (agentId: string, q: string) =>
    fetchApi<{
      project_root?: string
      git_branch?: string | null
      results?: Array<{ name: string; path: string; type: 'dir' | 'file' }>
      truncated?: boolean
      error?: string
    }>(`/tools/project/search?agent_id=${encodeURIComponent(agentId)}&q=${encodeURIComponent(q)}`),
  getSkills: (projectRoot?: string, extraDirs?: string[]) =>
    fetchApi<any[]>(`/skills${skillScopeQuery(projectRoot, extraDirs)}`),
  getSkillDetail: (name: string, projectRoot?: string, extraDirs?: string[]) =>
    fetchApi<any>(`/skills/${name}${skillScopeQuery(projectRoot, extraDirs)}`),
  toggleSkill: (name: string) => fetchApi<{ name: string; enabled: boolean }>(`/skills/${name}/toggle`, { method: 'POST' }),

  getAgents: () => fetchApi<any[]>('/agents'),
  createAgent: (data: object) => fetchApi<any>('/agents', { method: 'POST', body: JSON.stringify(data) }),
  updateAgent: (id: string, data: object) => fetchApi<any>(`/agents/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteAgent: (id: string) => fetchApi<void>(`/agents/${id}`, { method: 'DELETE' }),
  activateAgent: (id: string) => fetchApi<any>(`/agents/${id}/activate`, { method: 'POST' }),
  checkPaths: (paths: string[]) => fetchApi<{ path: string; exists: boolean }[]>('/check-paths', {
    method: 'POST',
    body: JSON.stringify({ paths }),
  }),

  getSessions: (params?: { days?: number; includeSessionId?: string }) => {
    const qs = new URLSearchParams()
    if (params?.days !== undefined) qs.set('days', String(params.days))
    if (params?.includeSessionId) qs.set('include_session_id', params.includeSessionId)
    const query = qs.toString()
    return fetchApi<any[]>(`/sessions${query ? '?' + query : ''}`)
  },
  createSession: (data: { title?: string; agent_id?: string; model?: string }) =>
    fetchApi<{ id: string; title: string }>('/sessions', { method: 'POST', body: JSON.stringify(data) }),
  updateSession: (id: string, data: { title?: string; model?: string; is_pinned?: boolean }) =>
    fetchApi<any>(`/sessions/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteSession: (id: string) =>
    fetchApi<void>(`/sessions/${id}`, { method: 'DELETE' }),
  getSessionMessages: (id: string, params?: { limit?: number; offset?: number }) => {
    const qs = new URLSearchParams()
    if (params?.limit !== undefined) qs.set('limit', String(params.limit))
    if (params?.offset !== undefined) qs.set('offset', String(params.offset))
    const query = qs.toString()
    return fetchApi<{ total: number; offset: number; limit: number; messages: any[] }>(
      `/sessions/${id}/messages${query ? '?' + query : ''}`
    )
  },
  getMessageTraces: (sessionId: string, messageId: string) =>
    fetchApi<{ traces: any[] }>(`/sessions/${sessionId}/messages/${messageId}/traces`),

  // 线程运行状态：刷新页面/断流后判断"这一轮是否还在服务端跑"，以及远程停止
  getThreadRunStatus: (id: string) =>
    fetchApi<{ running: boolean }>(`/threads/${id}/run-status`),
  cancelThreadRun: (id: string) =>
    fetchApi<{ ok: boolean; thread_id: string }>(`/threads/${id}/runs/cancel`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),

  // Automation tasks
  getAutomationTasks: () => fetchApi<any[]>('/automation/tasks'),
  getAutomationTimezone: () => fetchApi<{ timezone: string }>('/automation/timezone'),
  createAutomationTask: (data: object) =>
    fetchApi<any>('/automation/tasks', { method: 'POST', body: JSON.stringify(data) }),
  updateAutomationTask: (id: string, data: object) =>
    fetchApi<any>(`/automation/tasks/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteAutomationTask: (id: string) =>
    fetchApi<void>(`/automation/tasks/${id}`, { method: 'DELETE' }),
  pauseAutomationTask: (id: string) =>
    fetchApi<any>(`/automation/tasks/${id}/pause`, { method: 'POST' }),
  resumeAutomationTask: (id: string) =>
    fetchApi<any>(`/automation/tasks/${id}/resume`, { method: 'POST' }),
  runAutomationTask: (id: string) =>
    fetchApi<any>(`/automation/tasks/${id}/run`, { method: 'POST' }),
  getAutomationTaskRuns: (id: string) =>
    fetchApi<{ items: any[]; total: number }>(`/automation/tasks/${id}/runs`),
  getAutomationRuns: () => fetchApi<{ items: any[]; total: number }>('/automation/runs'),
  rerunAutomation: (id: string) =>
    fetchApi<any>(`/automation/runs/${id}/rerun`, { method: 'POST' }),
  testAutomationNotification: (target: object) =>
    fetchApi<{ status: 'sent' | 'failed'; error: string | null }>('/automation/notifications/test', {
      method: 'POST',
      body: JSON.stringify({ target }),
    }),

  getSummarization: () => fetchApi<{ enabled: boolean; default_model: string; trigger: any; keep: any }>('/settings/summarization'),
  updateSummarization: (data: { enabled?: boolean; default_model?: string; trigger?: any; keep?: any }) =>
    fetchApi<any>('/settings/summarization', { method: 'PUT', body: JSON.stringify(data) }),

  // Prompt library
  getPrompts: () => fetchApi<any[]>('/prompts'),
  createPrompt: (data: { name: string; content: string }) =>
    fetchApi<any>('/prompts', { method: 'POST', body: JSON.stringify(data) }),
  updatePrompt: (id: string, data: { name?: string; content?: string }) =>
    fetchApi<any>(`/prompts/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deletePrompt: (id: string) => fetchApi<void>(`/prompts/${id}`, { method: 'DELETE' }),

  // Agent ↔ prompt bindings
  getAgentPrompts: (agentId: string) => fetchApi<string[]>(`/agents/${agentId}/prompts`),
  setAgentPrompts: (agentId: string, promptIds: string[]) =>
    fetchApi<string[]>(`/agents/${agentId}/prompts`, { method: 'PUT', body: JSON.stringify({ prompt_ids: promptIds }) }),

  // File changes
  getFileChanges: (sessionId: string) =>
    fetchApi<{ session_id: string; git_base_hash: string | null; git_available?: boolean; files: any[]; sub_sessions?: any[]; rounds?: any[] }>(
      `/sessions/${sessionId}/file-changes`
    ),
  getFileDiff: (sessionId: string, filePath: string, round?: number | null) =>
    fetchApi<{ file_path: string; final_type: string; hunks: any[]; change_count: number }>(
      `/sessions/${sessionId}/file-changes/diff?file_path=${encodeURIComponent(filePath)}${round != null ? `&round=${round}` : ''}`
    ),
  getGitDiff: (sessionId: string, baseline: string = 'session', commit?: string) =>
    fetchApi<{
      available: boolean
      base_hash?: string
      baseline?: string
      baseline_label?: string
      diff?: string
      reason?: string
    }>(
      `/sessions/${sessionId}/git-diff?baseline=${encodeURIComponent(baseline)}${commit ? `&commit=${encodeURIComponent(commit)}` : ''}`
    ),
  getGitCommits: (sessionId: string) =>
    fetchApi<{
      available: boolean
      commits: Array<{ hash: string; short_hash: string; subject: string }>
      reason?: string
    }>(`/sessions/${sessionId}/git-diff/commits`),
  getGitDiffFiles: (sessionId: string, baseline: string = 'session', commit?: string) =>
    fetchApi<{
      available: boolean
      base_hash?: string
      baseline?: string
      baseline_label?: string
      files?: Array<{
        file_path: string
        change_type: string
        additions: number
        deletions: number
      }>
      reason?: string
    }>(`/sessions/${sessionId}/git-diff/files?baseline=${encodeURIComponent(baseline)}${commit ? `&commit=${encodeURIComponent(commit)}` : ''}`),
  getGitFileDiff: (sessionId: string, filePath: string, baseline: string = 'session', commit?: string) =>
    fetchApi<{
      available: boolean
      file_path?: string
      baseline?: string
      baseline_label?: string
      diff?: string
      reason?: string
    }>(
      `/sessions/${sessionId}/git-diff/file?file_path=${encodeURIComponent(filePath)}&baseline=${encodeURIComponent(baseline)}${commit ? `&commit=${encodeURIComponent(commit)}` : ''}`
    ),

  // Token 用量统计（docs/tasks/token_stats.md §5）
  getUsageSummary: (params: { from: string; to: string; group_by: string; granularity: string; include_sub: boolean }) =>
    fetchApi<{ rows: UsageSummaryRow[]; group_by: string[]; granularity: string; unpriced_models: string[] }>(
      `/admin/usage/summary?${new URLSearchParams({
        from: params.from, to: params.to, group_by: params.group_by,
        granularity: params.granularity, include_sub: String(params.include_sub),
      })}`
    ),
  getUsageTotals: (params: { from: string; to: string; include_sub: boolean }) =>
    fetchApi<UsageTotals>(`/admin/usage/totals?${new URLSearchParams({
      from: params.from, to: params.to, include_sub: String(params.include_sub),
    })}`),
  getUsageTopSessions: (params: { from: string; to: string; include_sub: boolean }) =>
    fetchApi<{ rows: UsageSessionRow[] }>(`/admin/usage/top-sessions?${new URLSearchParams({
      from: params.from, to: params.to, include_sub: String(params.include_sub),
    })}`),
  getUsageSessionDetail: (sessionId: string) =>
    fetchApi<{ rows: UsageCallRow[] }>(`/admin/usage/session/${sessionId}`),
  getPricing: () => fetchApi<{ rows: PriceRow[] }>('/admin/usage/pricing'),
  addPricing: (data: { model: string; kind: string; price_per_1m: number; effective_from?: string; note?: string }) =>
    fetchApi<PriceRow>('/admin/usage/pricing', { method: 'POST', body: JSON.stringify(data) }),
  getMyUsage: (params: { from: string; to: string; group_by: string; granularity: string; include_sub: boolean }) =>
    fetchApi<{ rows: UsageSummaryRow[]; totals: UsageTotals; group_by: string[]; granularity: string; unpriced_models: string[] }>(
      `/me/usage?${new URLSearchParams({
        from: params.from, to: params.to, group_by: params.group_by,
        granularity: params.granularity, include_sub: String(params.include_sub),
      })}`
    ),

  // 数据清理 / 瘦身（参见 docs/adr/adr-001-data-cleanup.md）
  previewCleanup: (data: {
    keep_days: number
    skip_pinned?: boolean
    skip_active?: boolean
    active_session_ids?: string[]
  }) =>
    fetchApi<{
      would_delete_sessions: number
      would_delete_messages: number
      would_delete_threads: number
      affected_session_ids: string[]
    }>('/admin/cleanup/preview', { method: 'POST', body: JSON.stringify(data) }),
  cleanupData: (data: {
    keep_days: number
    skip_pinned?: boolean
    skip_active?: boolean
    active_session_ids?: string[]
  }) =>
    fetchApi<{
      deleted_sessions: number
      deleted_messages: number
      deleted_threads: number
      kept_sessions: number
      errors: Array<{ session_id?: string; phase: string; error: string }>
    }>('/admin/cleanup', { method: 'POST', body: JSON.stringify(data) }),
  vacuumDatabases: () =>
    fetchApi<{
      data: { success: boolean; path: string; error: string | null }
      checkpoints: { success: boolean; path: string; error: string | null }
    }>('/admin/vacuum', { method: 'POST' }),
}

export async function fetchAvailableSubagents(): Promise<Array<{
  id: string
  name: string
  display_name: string | null
  source: string
  description: string
}>> {
  return fetchApi('/agents/available-subagents')
}

export async function downloadUsageCsv(params: {
  from: string
  to: string
  group_by: string
  granularity: string
  include_sub: boolean
}): Promise<void> {
  const qs = new URLSearchParams({
    from: params.from, to: params.to, group_by: params.group_by,
    granularity: params.granularity, include_sub: String(params.include_sub),
  })
  const response = await fetch(`${BASE_URL}/admin/usage/export.csv?${qs}`, {
    headers: getAuthHeaders(),
  })
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`)
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `usage_${params.from}_${params.to}.csv`
  a.click()
  URL.revokeObjectURL(url)
}
