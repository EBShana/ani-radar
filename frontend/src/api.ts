export interface BgmSubject {
  id: number
  name: string
  name_cn: string
  aliases: string[]
  platform: string
  studio: string
  region: string
  air_date: string
  air_weekday: number | null
  total_episodes: number
  summary: string
  score: number
  rank: number
  nsfw: boolean
  tags: string[]
  cover_url: string
  source: string
  subscribed?: boolean
  series_id?: number | null
}

export interface CatalogBrowseParams {
  q?: string
  year?: string
  season?: string
  weekday?: number | null
  platform?: string
  studio?: string
  region?: string
  tag?: string
  min_score?: number | null
  hide_nsfw?: boolean
  hide_subscribed?: boolean
  sort?: string
  page?: number
  page_size?: number
}

export interface CatalogBrowseResponse {
  items: BgmSubject[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface CatalogFacetsResponse {
  years: Array<{ name: string; count: number }>
  regions: Array<{ name: string; count: number }>
  platforms: Array<{ name: string; count: number }>
  studios: Array<{ name: string; count: number }>
  tags: Array<{ name: string; count: number }>
}

export interface CoverCrawlerStatus {
  running: boolean
  enabled: boolean
  interval_seconds: number
  total_subjects: number
  covered_subjects: number
  no_cover_subjects?: number
  processed_subjects?: number
  missing_subjects: number
  priority_queue_size: number
  crawled_this_session: number
  last_subject_id: number | null
  last_subject_name: string
  last_error: string
}

export interface SeriesEpisode {
  id: number
  series_id: number
  bgm_episode_id: number | null
  season: number
  ep_number: number
  ep_type: number
  title: string
  air_date: string
  status: 'missing' | 'grabbed' | 'available'
  file_path: string
  renamer_operation_id: string
  subgroup?: string
  subgroup_tier?: 'preferred' | 'fallback' | ''
  source_tier?: 'web' | 'bd' | ''
  qb_info_hash?: string
}

export interface SeriesItem {
  id: number
  bangumi_id: number
  tmdb_id: number | null
  title: string
  original_title: string
  cover_url: string
  media_type: string
  season: number
  monitored: boolean
  air_date: string
  total_episodes: number
  preset_id?: number | null
  downloader_type?: 'p115' | 'qbittorrent' | string
  group_id: string
  target_dir: string
  naming_preset_id: string
  transfer_mode: string
  mikan_bangumi_id: string
  search_keywords: string[]
  filter_rules: Record<string, unknown>
  locked_subgroup?: string
  subscribe_mode?: 'web_only' | 'web_and_bd' | 'bd_only'
  bd_upgrade_rule_id?: number | null
  bd_status?: 'disabled' | 'waiting_air' | 'searching' | 'upgradable' | 'completed' | 'dormant'
  bd_subgroup?: string
  bd_subgroup_rank?: number | null
  bd_last_checked_at?: string | null
  bd_next_check_at?: string | null
  bd_empty_checks?: number
  episode_stats?: {
    total: number
    available: number
    grabbed: number
    missing: number
  }
  region?: string
  platform?: string
  studio?: string
  tags?: string[]
  score?: number
  rank?: number
  air_weekday?: number | null
  created_at?: string
  updated_at?: string
}

export interface KnownSubgroupItem {
  name: string
  aliases: string[]
  category: 'web' | 'bd' | 'both' | string
  source: 'builtin' | 'discovered' | string
  seen_count: number
  pinyin: string
  initials: string
}

export interface ReleaseItem {
  guid: string
  title: string
  indexer_name: string
  download_url: string
  magnet_url: string
  torrent_url: string
  info_hash: string
  size_bytes: number
  seeders: number | null
  leechers: number | null
  published_at: string | null
  page_url: string
  parsed: {
    subgroup: string
    resolution: string
    source: string
    codec: string
    bit_depth: string
    languages: string[]
    episode: number | null
    episode_range: [number, number] | null
    is_batch: boolean
    is_special: boolean
  }
  accepted: boolean
  score: number
  match_reasons: string[]
}

export interface RenamerWorkflowPreset {
  id: string
  name: string
  naming_preset_id?: string
  transfer_mode?: string
  scraper_enabled?: boolean
  is_default?: boolean
}

export interface RenamerIntegrationConfig {
  default_workflow_preset_id?: string
  default_workflow_preset_name?: string
  workflow_presets?: RenamerWorkflowPreset[]
}

export interface DownloadTask {
  id: string
  downloader_type: string
  source_url: string
  source_title: string
  info_hash: string
  staging_folder_cid: number
  staging_folder_name: string
  ingest_relative_path: string
  series_id: number | null
  bangumi_id: number | null
  tmdb_id: number | null
  media_type: string
  season: number | null
  workflow_preset_id?: string
  naming_preset_id?: string
  target_dir: string
  transfer_mode: string
  scrape?: boolean | null
  subgroup?: string
  subgroup_tier?: string
  is_upgrade?: boolean
  upgrade_kind?: '' | 'subgroup' | 'bd' | string
  bd_subgroup_rank?: number | null
  status: string
  download_progress: number
  cloud_file_count: number
  mount_stable_hits: number
  renamer_job_id: string
  renamer_operation_id: string
  renamer_status: string
  renamer_message: string
  ingested_episodes: string[] | null
  error_message: string
  created_at: string
  updated_at: string
}

export interface AppSettingsData {
  media_root: string
  webhook_base_url: string
  default_downloader_type: 'p115' | 'qbittorrent'
  p115_staging_cid: number
  p115_staging_relative_path: string
  p115_default_target_dir: string
  p115_default_transfer_mode: '' | 'move' | 'hardlink'
  p115_workflow_preset_id: string
  p115_poll_interval_seconds: number
  p115_check_mount_readiness: boolean
  p115_mount_stable_checks: number
  p115_mount_wait_timeout_seconds: number
  p115_download_timeout_seconds: number
  p115_cleanup_staging_dir_on_done: boolean
  p115_cleanup_offline_record_on_done: boolean
  qb_base_url: string
  qb_username: string
  qb_password: string
  qb_category: string
  qb_save_path: string
  qb_relative_path: string
  qb_default_target_dir: string
  qb_default_transfer_mode: '' | 'hardlink' | 'move'
  qb_workflow_preset_id: string
  anime_renamer_base_url: string
  anime_renamer_api_key: string
  anime_renamer_default_group_id: string
  anime_renamer_default_workflow_preset_id: string
  anime_renamer_default_naming_preset_id: string
  anime_renamer_default_scrape: boolean | null
  anime_renamer_default_conflict_policy: '' | 'skip' | 'overwrite' | 'suffix'
  anime_renamer_reconcile_interval_seconds: number
  bgm_archive_latest_url: string
  bgm_api_base_url: string
  bgm_user_agent: string
  bgm_access_token: string
  bgm_calendar_sync_hours: number
  bgm_cover_crawl_enabled: boolean
  bgm_cover_crawl_interval_seconds: number
  mikan_base_url: string
  dmhy_base_url: string
  nyaa_base_url: string
  indexer_proxy: string
  indexer_timeout_seconds: number
  rss_auto_poll_enabled: boolean
  rss_auto_poll_interval_minutes: number
  rss_default_channels: string[]
  default_preferred_subgroups: string[]
  default_include_keywords: string[]
  default_exclude_keywords: string[]
  default_preferred_resolutions: string[]
  default_min_size_mb: number | null
  default_max_size_mb: number | null
}

export interface IndexerConfigItem {
  id: number
  name: string
  indexer_type: string
  base_url: string
  config_json: Record<string, unknown>
  enabled: boolean
  poll_interval_seconds: number
  last_polled_at: string | null
  last_error: string
}

export interface SubscriptionPreset {
  id: number
  name: string
  description: string
  is_default: boolean
  downloader_type: 'p115' | 'qbittorrent'
  transfer_mode: 'move' | 'hardlink'
  target_dir: string
  group_id: string
  naming_preset_id: string
  scrape: boolean
  conflict_policy: '' | 'skip' | 'overwrite' | 'suffix'
  channels: string[]
  preferred_subgroups: string[]
  fallback_subgroups: string[]
  allow_any_fallback: boolean
  include_keywords: string[]
  exclude_keywords: string[]
  preferred_resolutions: string[]
  preferred_languages: string[]
  min_size_mb: number | null
  max_size_mb: number | null
  subscribe_mode: 'web_only' | 'web_and_bd' | 'bd_only'
  bd_upgrade_rule_id: number | null
  created_at?: string
  updated_at?: string
}

export type SubscriptionPresetPayload = Omit<SubscriptionPreset, 'id' | 'created_at' | 'updated_at'>

export interface BdUpgradeRule {
  id: number
  name: string
  description: string
  preferred_subgroups: string[]
  allow_any_fallback: boolean
  include_keywords: string[]
  exclude_keywords: string[]
  preferred_resolutions: string[]
  channels: string[]
  downloader_type: '' | 'p115' | 'qbittorrent'
  transfer_mode: '' | 'move' | 'hardlink'
  target_dir: string
  workflow_preset_id: string
  delete_old_qb_torrents: boolean
  max_backoff_days: number
  dormant_after_empty_checks: number
  created_at?: string
  updated_at?: string
}

export type BdUpgradeRulePayload = Omit<BdUpgradeRule, 'id' | 'created_at' | 'updated_at'>

export interface AutoSubscribeRule {
  id: number
  name: string
  description: string
  enabled: boolean
  year: string
  season: '' | 'winter' | 'spring' | 'summer' | 'fall'
  air_date_from: string
  regions: string[]
  platforms: string[]
  studios: string[]
  include_tags: string[]
  tag_match_mode: 'any' | 'all'
  exclude_tags: string[]
  include_keywords: string[]
  exclude_keywords: string[]
  min_score: number | null
  max_rank: number | null
  hide_nsfw: boolean
  preset_id: number | null
  preferred_subgroups: string[]
  fallback_subgroups: string[]
  allow_any_fallback: boolean
  max_per_run: number
  last_run_at: string | null
  last_matched_count: number
  total_subscribed_count: number
}

export type AutoSubscribeRulePayload = Omit<
  AutoSubscribeRule,
  'id' | 'last_run_at' | 'last_matched_count' | 'total_subscribed_count'
>

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  const text = await resp.text()
  const data = text ? JSON.parse(text) : null
  if (!resp.ok) {
    throw new Error(data?.detail || data?.message || `HTTP ${resp.status}`)
  }
  return data as T
}

export const api = {
  // Catalog
  getSyncStatus: () =>
    request<{
      local_subjects: number
      local_episodes: number
      sync_state: {
        archive_name: string
        status: string
        subjects_imported: number
        episodes_imported: number
        relations_imported: number
        last_synced_at: string | null
        error_message: string
      } | null
    }>('/api/catalog/sync-status'),
  syncArchive: (force = false) =>
    request<{ ok: boolean; status?: string; message?: string }>(
      `/api/catalog/sync-archive?force=${force}&async_mode=true`,
      { method: 'POST' },
    ),
  syncCalendar: () =>
    request<{ ok: boolean; days: number }>('/api/catalog/sync-calendar', { method: 'POST' }),
  searchCatalog: (q: string, limit = 24) =>
    request<BgmSubject[]>(
      `/api/catalog/search?q=${encodeURIComponent(q)}&limit=${limit}&api_fallback=true`,
    ),
  browseCatalog: (params: CatalogBrowseParams) => {
    const qs = new URLSearchParams()
    if (params.q) qs.set('q', params.q)
    if (params.year) qs.set('year', params.year)
    if (params.season) qs.set('season', params.season)
    if (params.weekday) qs.set('weekday', String(params.weekday))
    if (params.platform) qs.set('platform', params.platform)
    if (params.studio) qs.set('studio', params.studio)
    if (params.region) qs.set('region', params.region)
    if (params.tag) qs.set('tag', params.tag)
    if (params.min_score) qs.set('min_score', String(params.min_score))
    if (params.hide_nsfw !== undefined) qs.set('hide_nsfw', String(params.hide_nsfw))
    if (params.hide_subscribed !== undefined) qs.set('hide_subscribed', String(params.hide_subscribed))
    if (params.sort) qs.set('sort', params.sort)
    qs.set('page', String(params.page || 1))
    qs.set('page_size', String(params.page_size || 64))
    return request<CatalogBrowseResponse>(`/api/catalog/browse?${qs.toString()}`)
  },
  browseCatalogIds: (params: CatalogBrowseParams, maxIds = 1000) => {
    const qs = new URLSearchParams()
    if (params.q) qs.set('q', params.q)
    if (params.year) qs.set('year', params.year)
    if (params.season) qs.set('season', params.season)
    if (params.weekday) qs.set('weekday', String(params.weekday))
    if (params.platform) qs.set('platform', params.platform)
    if (params.studio) qs.set('studio', params.studio)
    if (params.region) qs.set('region', params.region)
    if (params.tag) qs.set('tag', params.tag)
    if (params.min_score) qs.set('min_score', String(params.min_score))
    if (params.hide_nsfw !== undefined) qs.set('hide_nsfw', String(params.hide_nsfw))
    if (params.hide_subscribed !== undefined) qs.set('hide_subscribed', String(params.hide_subscribed))
    if (params.sort) qs.set('sort', params.sort)
    qs.set('max_ids', String(maxIds))
    return request<{
      total_unsubscribed: number
      ids: number[]
      truncated: boolean
      max_ids: number
    }>(`/api/catalog/browse-ids?${qs.toString()}`)
  },
  getCatalogFacets: () => request<CatalogFacetsResponse>('/api/catalog/facets'),
  getSubjectDetail: (id: number, refresh = false) =>
    request<{
      subject: BgmSubject
      episodes: Array<{ id: number; ep_type: number; sort: number; name: string; name_cn: string; air_date: string }>
      relations: Array<{ related_subject_id: number; relation_type: number; name: string; name_cn: string }>
    }>(`/api/catalog/subjects/${id}?refresh=${refresh}`),
  getCoverCrawlerStatus: () => request<CoverCrawlerStatus>('/api/catalog/cover-crawler/status'),
  startCoverCrawler: () =>
    request<{ ok: boolean; status: CoverCrawlerStatus }>('/api/catalog/cover-crawler/start', {
      method: 'POST',
    }),
  stopCoverCrawler: () =>
    request<{ ok: boolean; status: CoverCrawlerStatus }>('/api/catalog/cover-crawler/stop', {
      method: 'POST',
    }),
  resetNoCoverCrawler: (onlyNsfw = false) =>
    request<{ ok: boolean; reset_count: number; status: CoverCrawlerStatus }>(
      `/api/catalog/cover-crawler/reset-none?only_nsfw=${onlyNsfw}`,
      { method: 'POST' },
    ),
  reindexLocalArchive: () =>
    request<{ ok: boolean; message: string }>('/api/catalog/reindex-local-archive', {
      method: 'POST',
    }),

  // Series Library
  listSeries: () => request<SeriesItem[]>('/api/series'),
  getSeriesDetail: (id: number) =>
    request<{ series: SeriesItem; episodes: SeriesEpisode[] }>(`/api/series/${id}`),
  subscribeSeries: (body: {
    bangumi_id: number
    tmdb_id?: number | null
    season?: number
    preset_id?: number | null
    downloader_type?: '' | 'p115' | 'qbittorrent'
    target_dir?: string
    mikan_bangumi_id?: string
    filter_rules?: Record<string, unknown>
    subscribe_mode?: '' | 'web_only' | 'web_and_bd' | 'bd_only'
    bd_upgrade_rule_id?: number | null
  }) => request<SeriesItem>('/api/series', { method: 'POST', body: JSON.stringify(body) }),
  batchSubscribeSeries: (body: {
    bangumi_ids: number[]
    preset_id?: number | null
    season?: number
    filter_rules?: Record<string, unknown>
    subscribe_mode?: '' | 'web_only' | 'web_and_bd' | 'bd_only'
    bd_upgrade_rule_id?: number | null
  }) =>
    request<{
      ok: boolean
      requested_count: number
      subscribed_count: number
      skipped_count: number
      failed_count: number
      subscribed: Array<{ series_id: number; bangumi_id: number; title: string }>
      skipped_ids: number[]
      errors: string[]
    }>('/api/series/batch', { method: 'POST', body: JSON.stringify(body) }),
  batchDeleteSeries: (body: { series_ids: number[]; delete_files: boolean }) =>
    request<{
      ok: boolean
      deleted_count: number
      deleted_series_ids: number[]
      not_found_ids: number[]
      delete_files: boolean
      deleted_files_count: number
      deleted_dirs_count: number
      file_errors: string[]
    }>('/api/series/batch-delete', { method: 'POST', body: JSON.stringify(body) }),
  batchUpdateSeries: (body: {
    series_ids: number[]
    apply_preset_id?: number | null
    monitored?: boolean | null
    downloader_type?: 'p115' | 'qbittorrent' | null
    subscribe_mode?: 'web_only' | 'web_and_bd' | 'bd_only' | null
    bd_upgrade_rule_id?: number | null
    clear_bd_upgrade_rule?: boolean
  }) =>
    request<{ ok: boolean; updated_count: number }>('/api/series/batch-update', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateSeries: (id: number, body: Record<string, unknown>) =>
    request<SeriesItem>(`/api/series/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteSeries: (id: number, deleteFiles = false) =>
    request<{
      ok: boolean
      deleted_files_count?: number
      deleted_dirs_count?: number
      file_errors?: string[]
    }>(`/api/series/${id}?delete_files=${deleteFiles}`, { method: 'DELETE' }),
  searchSeriesReleases: (id: number, channels = 'mikan,dmhy,nyaa', keyword = '') =>
    request<{
      series_id: number
      keyword: string
      total: number
      errors: Record<string, string>
      items: ReleaseItem[]
    }>(
      `/api/series/${id}/search?channels=${encodeURIComponent(channels)}&keyword=${encodeURIComponent(keyword)}`,
    ),
  searchMissingForSeries: (id: number, dryRun = false) =>
    request<{
      series_id: number
      series_title: string
      aired_missing_count: number
      searched_queries: string[]
      checked_releases: number
      grabbed: Array<{
        series_id: number
        series_title: string
        episode_key: number | string
        title: string
        indexer: string
        score: number
        task_id?: string
        task_status?: string
      }>
      errors: Record<string, string>
      skipped_reason?: string
    }>(`/api/series/${id}/search-missing?dry_run=${dryRun}`, { method: 'POST' }),
  searchMissingAllSeries: (seriesIds?: number[], dryRun = false) =>
    request<{
      ok: boolean
      dry_run: boolean
      total_series_checked: number
      searched_series_count: number
      total_grabbed: number
      grabbed: Array<{
        series_id: number
        series_title: string
        episode_key: number | string
        title: string
        indexer: string
        score: number
        task_id?: string
        task_status?: string
      }>
      errors: Record<string, string>
    }>(`/api/series/search-missing-all?dry_run=${dryRun}`, {
      method: 'POST',
      body: JSON.stringify(seriesIds && seriesIds.length > 0 ? { series_ids: seriesIds } : {}),
    }),

  // Indexers
  searchIndexers: (q: string, channels = 'mikan,dmhy,nyaa') =>
    request<{
      keyword: string
      total: number
      errors: Record<string, string>
      items: ReleaseItem[]
    }>(`/api/indexers/search?q=${encodeURIComponent(q)}&channels=${encodeURIComponent(channels)}`),
  latestIndexers: (channel = 'mikan', limit = 30) =>
    request<{ channel: string; total: number; items: ReleaseItem[] }>(
      `/api/indexers/latest?channel=${encodeURIComponent(channel)}&limit=${limit}`,
    ),
  listKnownSubgroups: (scope: 'all' | 'web' | 'bd' = 'all') =>
    request<{ total: number; scope: string; items: KnownSubgroupItem[] }>(
      `/api/indexers/subgroups?scope=${scope}`,
    ),
  grabRelease: (body: {
    series_id?: number | null
    downloader_type?: '' | 'p115' | 'qbittorrent'
    bangumi_id?: number | null
    tmdb_id?: number | null
    season?: number | null
    title?: string
    guid?: string
    indexer_name?: string
    download_url?: string
    magnet_url?: string
    torrent_url?: string
    info_hash?: string
    size_bytes?: number
  }) => request<DownloadTask>('/api/indexers/grab', { method: 'POST', body: JSON.stringify(body) }),
  triggerAutoPoll: (dryRun = false) =>
    request<{
      monitored_series: number
      checked_releases: number
      grabbed: Array<Record<string, unknown>>
      errors: Record<string, string>
    }>(`/api/indexers/auto-poll?dry_run=${dryRun}`, { method: 'POST' }),

  // Tasks
  listTasks: () => request<DownloadTask[]>('/api/tasks?limit=150'),
  pollTask: (id: string) => request<DownloadTask>(`/api/tasks/${id}/poll`, { method: 'POST' }),
  retryTask: (id: string) => request<DownloadTask>(`/api/tasks/${id}/retry`, { method: 'POST' }),
  cleanupTasks: (scope: 'done' | 'failed' | 'terminal' = 'done') =>
    request<{ ok: boolean; scope: string; deleted_count: number }>(
      `/api/tasks/cleanup?scope=${scope}`,
      { method: 'DELETE' },
    ),
  retryAllFailedTasks: () =>
    request<{
      ok: boolean
      total_retried: number
      succeeded_count: number
      still_failed_count: number
      tasks: DownloadTask[]
    }>('/api/tasks/retry-failed', { method: 'POST' }),
  undoTask: (id: string) => request<{ ok: boolean }>(`/api/tasks/${id}/undo`, { method: 'POST' }),

  // 115 & Renamer
  testP115: () =>
    request<{
      ok: boolean
      auth_mode: string
      staging_cid: number
      staging_relative_path: string
      user: Record<string, unknown>
    }>('/api/p115/test', { method: 'POST' }),
  updateP115Config: (body: Record<string, unknown>) =>
    request<{ ok: boolean; staging_cid: number; staging_relative_path: string }>(
      '/api/p115/config',
      { method: 'POST', body: JSON.stringify(body) },
    ),
  listP115Dirs: (cid = 0) =>
    request<{ ok: boolean; parent_cid: number; dirs: Array<{ cid: number; name: string }> }>(
      `/api/p115/dirs?cid=${cid}`,
    ),
  createP115Qr: (app = 'alipaymini') =>
    request<{
      uid: string
      app: string
      qrcode_content: string
      qrcode_image_base64: string
    }>(`/api/p115/qrcode?app=${encodeURIComponent(app)}`, { method: 'POST' }),
  checkP115Qr: (uid: string) =>
    request<{ status: string; message: string }>(`/api/p115/qrcode/${encodeURIComponent(uid)}`),
  testRenamer: () =>
    request<{
      ok: boolean
      health: unknown
      groups: Array<{ id?: string; name?: string }> | Record<string, unknown>
      naming_presets: Array<{ id?: string; name?: string }> | Record<string, unknown>
      integration_config?: RenamerIntegrationConfig
      workflow_presets?: RenamerWorkflowPreset[]
    }>('/api/renamer/test'),
  getRenamerIntegrationConfig: () =>
    request<RenamerIntegrationConfig>('/api/renamer/integration-config'),

  // Persistent Global Settings
  getSettings: () => request<{ settings: AppSettingsData }>('/api/settings'),
  updateSettings: (settings: Partial<AppSettingsData>) =>
    request<{ ok: boolean; settings: AppSettingsData }>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify({ settings }),
    }),

  // Custom Indexer Configs
  listIndexerConfigs: () => request<IndexerConfigItem[]>('/api/indexers/configs'),
  createIndexerConfig: (body: {
    name: string
    indexer_type: 'mikan' | 'dmhy' | 'nyaa' | 'rss'
    base_url: string
    poll_interval_seconds?: number
    enabled?: boolean
  }) =>
    request<{ id: number; name: string }>('/api/indexers/configs', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateIndexerConfig: (id: number, body: Record<string, unknown>) =>
    request<{ ok: boolean }>(`/api/indexers/configs/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteIndexerConfig: (id: number) =>
    request<{ ok: boolean }>(`/api/indexers/configs/${id}`, { method: 'DELETE' }),

  // Subscription Rule Presets & qBittorrent
  listPresets: () => request<SubscriptionPreset[]>('/api/presets'),
  createPreset: (body: SubscriptionPresetPayload) =>
    request<SubscriptionPreset>('/api/presets', { method: 'POST', body: JSON.stringify(body) }),
  updatePreset: (id: number, body: SubscriptionPresetPayload) =>
    request<SubscriptionPreset>(`/api/presets/${id}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  setDefaultPreset: (id: number) =>
    request<SubscriptionPreset>(`/api/presets/${id}/set-default`, { method: 'POST' }),
  deletePreset: (id: number) =>
    request<{ ok: boolean }>(`/api/presets/${id}`, { method: 'DELETE' }),
  testQb: () =>
    request<{
      ok: boolean
      base_url: string
      version: string
      webapi_version: string
      save_path: string
      relative_path: string
      category: string
    }>('/api/qb/test', { method: 'POST' }),

  // Auto-Subscribe Rules
  listAutoSubscribeRules: () => request<AutoSubscribeRule[]>('/api/auto-subscribe/rules'),
  createAutoSubscribeRule: (body: AutoSubscribeRulePayload) =>
    request<AutoSubscribeRule>('/api/auto-subscribe/rules', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateAutoSubscribeRule: (id: number, body: AutoSubscribeRulePayload) =>
    request<AutoSubscribeRule>(`/api/auto-subscribe/rules/${id}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  toggleAutoSubscribeRule: (id: number, enabled: boolean) =>
    request<AutoSubscribeRule>(`/api/auto-subscribe/rules/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ enabled }),
    }),
  deleteAutoSubscribeRule: (id: number) =>
    request<{ ok: boolean }>(`/api/auto-subscribe/rules/${id}`, { method: 'DELETE' }),
  runAutoSubscribeRule: (id: number, dryRun = false) =>
    request<{
      rule_id: number
      rule_name: string
      dry_run: boolean
      matched_count: number
      subscribed_count?: number
      items: Array<Record<string, unknown>>
      errors: string[]
    }>(`/api/auto-subscribe/rules/${id}/run?dry_run=${dryRun}`, { method: 'POST' }),
  runAllAutoSubscribeRules: (dryRun = false) =>
    request<{
      dry_run: boolean
      rules_evaluated: number
      total_subscribed: number
      results: Array<Record<string, unknown>>
    }>(`/api/auto-subscribe/run-all?dry_run=${dryRun}`, { method: 'POST' }),

  // BD Upgrade Rules & BD Patrol
  listBdRules: () => request<BdUpgradeRule[]>('/api/bd-rules'),
  createBdRule: (body: BdUpgradeRulePayload) =>
    request<BdUpgradeRule>('/api/bd-rules', { method: 'POST', body: JSON.stringify(body) }),
  updateBdRule: (id: number, body: BdUpgradeRulePayload) =>
    request<BdUpgradeRule>(`/api/bd-rules/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteBdRule: (id: number) =>
    request<{ ok: boolean }>(`/api/bd-rules/${id}`, { method: 'DELETE' }),
  scanDueBdUpgrades: (maxSeries = 5, dryRun = false) =>
    request<{
      promoted_from_waiting: number
      due_checked: number
      grabbed_count: number
      results: Array<Record<string, unknown>>
    }>(`/api/bd-rules/scan-due?max_series=${maxSeries}&dry_run=${dryRun}`, { method: 'POST' }),
  searchSeriesBd: (seriesId: number, dryRun = false) =>
    request<{
      series_id: number
      series_title: string
      status: string
      reason: string
      grabbed: Record<string, unknown> | null
      candidates_checked: number
      next_check_at?: string | null
      errors: Record<string, string>
    }>(`/api/series/${seriesId}/search-bd?dry_run=${dryRun}`, { method: 'POST' }),
}

export function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '-'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let val = bytes
  let idx = 0
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024
    idx++
  }
  return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`
}
