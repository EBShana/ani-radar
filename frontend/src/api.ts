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
  release_version?: number
  qb_info_hash?: string
}

export type SubscribeMode = 'web_only' | 'web_and_bd' | 'bd_prefer' | 'bd_only'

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
  target_dir: string
  naming_preset_id: string
  transfer_mode: string
  mikan_bangumi_id: string
  mikan_subgroup_id?: string
  mikan_subgroups?: Array<{ id: string; name: string; rss_url?: string }>
  search_keywords: string[]
  filter_rules: Record<string, unknown>
  locked_subgroup?: string
  subscribe_mode?: SubscribeMode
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
  summary?: string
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
    version?: number
  }
  accepted: boolean
  score: number
  match_reasons: string[]
}

export interface NamingPresetOptions {
  subtitle_mode: 'follow' | 'keep'
  auto_append_ext: boolean
  auto_episode_padding: boolean
  max_filename_bytes: number
  forbidden_chars: string
  show_folder_template: string
  season_folder_template: string
  specials_dir: string
  preserve_structure: boolean
  movie_layout: 'folder' | 'special'
  special_folder_suffix: string
  default_season: number
  special_season_zero: boolean
  ova_policy: 'move' | 'ignore'
  special_video_policy: 'root' | 'season'
  special_folder_conflict: 'season' | 'merge'
}

export interface NamingPresetItem {
  id: string
  name: string
  is_default: boolean
  library_profile: string
  templates: {
    episode: { pattern: string; output_mode: string }
    special: { pattern: string; output_mode: string }
    movie: { pattern: string; output_mode: string }
  }
  options: NamingPresetOptions
  created_at?: string
  updated_at?: string
}

export interface TemplateFieldSpec {
  key: string
  label: string
  category: string
  example: string
  description: string
}

export interface TemplatePreviewSample {
  pattern: string
  filename: string
  relative_path: string
  subtitle_example: string
  errors: string[]
  warnings: string[]
}

export interface RenamerOperationItem {
  id: number
  seq: number
  category: string
  kind: string
  season: number | null
  episode: number | null
  ep_title: string
  original_path: string
  target_path: string
  status: string
  message: string
}

export interface RenamerOperationRecord {
  id: string
  task_id: string
  series_id: number | null
  bangumi_id: number | null
  tmdb_id: number | null
  work_title: string
  media_type: string
  preset_id: string
  preset_name: string
  source_path: string
  target_dir: string
  transfer_mode: string
  conflict_policy: string
  status: string
  message: string
  counts: { done?: number; skipped?: number; failed?: number; conflict?: number }
  scrape_summary: {
    works_scraped?: number
    nfo_written?: number
    images_downloaded?: number
    skipped?: number
    failed?: number
    errors?: string[]
  } | null
  scraped_files_count: number
  show_root: string
  created_at: string
  updated_at: string
  items?: RenamerOperationItem[]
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
  retry_count?: number
  next_retry_at?: string | null
  submitted_at?: string | null
  created_at: string
  updated_at: string
}

export interface P115QuotaInfo {
  month: string
  used: number
  limit: number
  remaining: number | null
  monthly_exceeded: boolean
  daily_date: string
  daily_used: number
  daily_limit: number
  daily_remaining: number | null
  daily_exceeded: boolean
  cloud: {
    total: number
    used: number
    surplus: number
  } | null
  cloud_exceeded: boolean
  exceeded: boolean
  exceeded_reason: '' | 'daily' | 'monthly' | 'cloud' | string
  defer_reason: string
  queued_count: number
}

export interface AppSettingsData {
  media_root: string
  default_downloader_type: 'p115' | 'qbittorrent'
  p115_staging_cid: string
  p115_staging_relative_path: string
  p115_default_target_dir: string
  p115_default_transfer_mode: 'move' | 'hardlink'
  p115_poll_interval_seconds: number
  p115_check_mount_readiness: boolean
  p115_mount_stable_checks: number
  p115_mount_wait_timeout_seconds: number
  p115_download_timeout_seconds: number
  p115_cleanup_staging_dir_on_done: boolean
  p115_cleanup_offline_record_on_done: boolean
  p115_monthly_quota: number
  p115_daily_quota: number
  p115_api_min_interval_ms: number
  task_auto_retry_max_attempts: number
  task_auto_retry_base_delay_seconds: number
  qb_base_url: string
  qb_username: string
  qb_password: string
  qb_category: string
  qb_save_path: string
  qb_relative_path: string
  qb_default_target_dir: string
  qb_default_transfer_mode: 'hardlink' | 'move'
  // Built-in Renamer & Scraper
  renamer_default_naming_preset_id: string
  renamer_default_conflict_policy: 'skip' | 'overwrite' | 'suffix'
  renamer_keep_empty_dirs: boolean
  renamer_asset_policy: 'move' | 'keep'
  renamer_scan_all_files: boolean
  renamer_ignore_special_dirs: boolean
  renamer_special_dir_names: string
  renamer_write_ignore_markers: boolean
  renamer_ignore_marker_files: string
  renamer_network_drive_mode: boolean
  renamer_network_drive_paths: string
  renamer_item_delay_ms: number
  renamer_scan_dir_delay_ms: number
  tmdb_api_key: string
  tmdb_lang: string
  name_language_order: 'cn_tw_jp_en' | 'cn_jp_tw_en' | 'cn_tw_en_jp'
  renamer_scraper_enabled: boolean
  renamer_scraper_write_nfo: boolean
  renamer_scraper_source_title: 'tmdb_first' | 'bangumi_first' | 'tmdb' | 'bangumi'
  renamer_scraper_source_overview: 'bangumi_first' | 'tmdb_first' | 'tmdb' | 'bangumi'
  renamer_scraper_source_episodes: 'bangumi_first' | 'tmdb_first' | 'tmdb' | 'bangumi'
  renamer_scraper_source_rating: 'bangumi_first' | 'tmdb_first' | 'tmdb' | 'bangumi'
  renamer_scraper_source_tags: 'merge' | 'bangumi_first' | 'tmdb_first' | 'tmdb' | 'bangumi'
  renamer_scraper_source_credits: 'bangumi_first' | 'tmdb_first' | 'tmdb' | 'bangumi'
  renamer_scraper_download_poster: boolean
  renamer_scraper_source_poster: 'tmdb_first' | 'bangumi_first' | 'tmdb' | 'bangumi'
  renamer_scraper_download_season_poster: boolean
  renamer_scraper_source_season_poster: 'tmdb_first' | 'bangumi_first' | 'tmdb' | 'bangumi'
  renamer_scraper_download_fanart: boolean
  renamer_scraper_download_episode_thumb: boolean
  renamer_scraper_overwrite_existing: boolean
  renamer_scraper_write_delay_ms: number
  renamer_scraper_write_concurrency: number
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
  naming_preset_id: string
  scrape: boolean
  conflict_policy: '' | 'skip' | 'overwrite' | 'suffix'
  channels: string[]
  preferred_subgroups: string[]
  fallback_subgroups: string[]
  allow_any_fallback: boolean
  prefer_batch: boolean
  include_keywords: string[]
  exclude_keywords: string[]
  preferred_resolutions: string[]
  preferred_languages: string[]
  min_size_mb: number | null
  max_size_mb: number | null
  subscribe_mode: SubscribeMode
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
  naming_preset_id: string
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
  prefer_batch: boolean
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
  let data: any = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}: ${text.slice(0, 200)}`)
      }
      throw new Error(`服务端返回非 JSON 响应: ${text.slice(0, 200)}`)
    }
  }
  if (!resp.ok) {
    const rawDetail = data?.detail ?? data?.message
    let msg = `HTTP ${resp.status}`
    if (typeof rawDetail === 'string' && rawDetail.trim()) {
      msg = rawDetail
    } else if (Array.isArray(rawDetail)) {
      msg = rawDetail
        .map((item) => {
          if (typeof item === 'string') return item
          if (item && typeof item === 'object') {
            const loc = Array.isArray(item.loc) ? item.loc.filter((x: unknown) => x !== 'body').join('.') : ''
            const text = item.msg || item.message || JSON.stringify(item)
            return loc ? `${loc}: ${text}` : String(text)
          }
          return String(item)
        })
        .join('；')
    } else if (rawDetail && typeof rawDetail === 'object') {
      msg = JSON.stringify(rawDetail)
    }
    throw new Error(msg)
  }
  return data as T
}

export const api = {
  // System
  getHealth: () =>
    request<{ status: string; service: string; version?: string }>('/api/health'),
  getLogs: (params?: { level?: string; q?: string; limit?: number }) => {
    const sp = new URLSearchParams()
    if (params?.level) sp.set('level', params.level)
    if (params?.q) sp.set('q', params.q)
    if (params?.limit) sp.set('limit', String(params.limit))
    return request<{
      items: Array<{ id: number; ts: string; level: string; logger: string; message: string }>
      total: number
      log_file: string
    }>(`/api/logs?${sp.toString()}`)
  },
  clearLogs: () => request<{ ok: boolean; cleared: number }>('/api/logs', { method: 'DELETE' }),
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
    subscribe_mode?: '' | SubscribeMode
    bd_upgrade_rule_id?: number | null
  }) => request<SeriesItem>('/api/series', { method: 'POST', body: JSON.stringify(body) }),
  batchSubscribeSeries: (body: {
    bangumi_ids: number[]
    preset_id?: number | null
    season?: number
    filter_rules?: Record<string, unknown>
    subscribe_mode?: '' | SubscribeMode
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
    subscribe_mode?: SubscribeMode | null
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
      bd_preferred_hit?: boolean
      bd_fallback_reason?: string
    }>(`/api/series/${id}/search-missing?dry_run=${dryRun}`, { method: 'POST' }),
  verifyAllSeriesFiles: (seriesIds?: number[]) =>
    request<{
      ok: boolean
      series_checked: number
      checked_episodes: number
      missing_reset_count: number
      orphan_grabbed_reset_count: number
      cleared_seen_count: number
      skipped_roots: Record<string, string>
      message: string
    }>('/api/series/verify-files', {
      method: 'POST',
      body: JSON.stringify(seriesIds && seriesIds.length > 0 ? { series_ids: seriesIds } : {}),
    }),
  verifySeriesFiles: (id: number) =>
    request<{
      ok: boolean
      series_checked: number
      checked_episodes: number
      missing_reset_count: number
      orphan_grabbed_reset_count: number
      cleared_seen_count: number
      skipped_roots: Record<string, string>
      message: string
    }>(`/api/series/${id}/verify-files`, { method: 'POST' }),
  resetSeriesEpisode: (seriesId: number, episodeId: number, deleteFile = false) =>
    request<{
      ok: boolean
      series_id: number
      episode_id: number
      ep_number: number
      deleted_files_count: number
      cleared_seen_count: number
      file_errors: string[]
      message: string
    }>(`/api/series/${seriesId}/episodes/${episodeId}/reset`, {
      method: 'POST',
      body: JSON.stringify({ delete_file: deleteFile }),
    }),
  switchSeriesSource: (
    seriesId: number,
    body: {
      target_subgroup: string
      source_type: 'web' | 'bd'
      mikan_subgroup_id?: string
      search_now?: boolean
    },
  ) =>
    request<{
      ok: boolean
      target_subgroup: string
      source_type: 'web' | 'bd'
      downgraded_episodes_count: number
      cleared_seen_count: number
      message: string
      search_result: Record<string, unknown> | null
      series: SeriesItem
    }>(`/api/series/${seriesId}/switch-source`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  resolveSeriesMikan: (seriesId: number, force = false) =>
    request<{
      ok: boolean
      status: 'bound' | 'already_bound' | 'not_found'
      mikan_bangumi_id: string
      mikan_subgroup_id: string
      subgroups: Array<{ id: string; name: string; rss_url?: string }>
      series: SeriesItem
    }>(`/api/series/${seriesId}/resolve-mikan?force=${force}`, {
      method: 'POST',
    }),
  batchResolveMikan: (seriesIds?: number[], force = false) =>
    request<{
      total: number
      bound: number
      already_bound: number
      not_found: number
      failed: number
      items: Array<{
        series_id: number
        title: string
        status: string
        mikan_bangumi_id?: string
        subgroup_count?: number
        error?: string
      }>
    }>('/api/series/batch-resolve-mikan', {
      method: 'POST',
      body: JSON.stringify({
        ...(seriesIds && seriesIds.length > 0 ? { series_ids: seriesIds } : {}),
        force,
      }),
    }),
  getSeriesMikanSubgroups: (seriesId: number, refresh = false) =>
    request<{
      series_id: number
      mikan_bangumi_id: string
      mikan_subgroup_id: string
      subgroups: Array<{ id: string; name: string; rss_url?: string }>
    }>(`/api/series/${seriesId}/mikan-subgroups?refresh=${refresh}`),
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
  searchIndexers: (
    q: string,
    channels = 'mikan,dmhy,nyaa',
    opts?: { mikan_bangumi_id?: string; mikan_subgroup_id?: string },
  ) => {
    const params = new URLSearchParams()
    if (q) params.set('q', q)
    params.set('channels', channels)
    if (opts?.mikan_bangumi_id) params.set('mikan_bangumi_id', opts.mikan_bangumi_id)
    if (opts?.mikan_subgroup_id) params.set('mikan_subgroup_id', opts.mikan_subgroup_id)
    return request<{
      keyword: string
      total: number
      errors: Record<string, string>
      items: ReleaseItem[]
    }>(`/api/indexers/search?${params.toString()}`)
  },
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
  listTasks: () => request<DownloadTask[]>('/api/tasks?limit=200'),
  pollTask: (id: string) => request<DownloadTask>(`/api/tasks/${id}/poll`, { method: 'POST' }),
  retryTask: (id: string) => request<DownloadTask>(`/api/tasks/${id}/retry`, { method: 'POST' }),
  cleanupTasks: (scope: 'done' | 'failed' | 'terminal' = 'done') =>
    request<{
      ok: boolean
      scope: string
      deleted_count: number
      reverted_episodes_count?: number
      cleared_seen_count?: number
    }>(`/api/tasks/cleanup?scope=${scope}`, { method: 'DELETE' }),
  deleteTask: (taskId: string) =>
    request<{
      ok: boolean
      task_id: string
      reverted_episodes_count?: number
      cleared_seen_count?: number
    }>(`/api/tasks/${encodeURIComponent(taskId)}`, { method: 'DELETE' }),
  retryAllFailedTasks: () =>
    request<{
      ok: boolean
      total_retried: number
      succeeded_count: number
      still_failed_count: number
      tasks: DownloadTask[]
    }>('/api/tasks/retry-failed', { method: 'POST' }),
  batchRetryTasks: (task_ids: string[]) =>
    request<{
      ok: boolean
      requested_count: number
      succeeded_count: number
      queued_count: number
      skipped_count: number
      failed_count: number
      errors: string[]
    }>('/api/tasks/batch-retry', { method: 'POST', body: JSON.stringify({ task_ids }) }),
  batchUndoTasks: (task_ids: string[]) =>
    request<{
      ok: boolean
      requested_count: number
      undone_count: number
      skipped_count: number
      failed_count: number
      errors: string[]
    }>('/api/tasks/batch-undo', { method: 'POST', body: JSON.stringify({ task_ids }) }),
  batchRescrapeTasks: (task_ids: string[], overwrite = true) =>
    request<{
      ok: boolean
      requested_count: number
      rescraped_count: number
      skipped_count: number
      failed_count: number
      nfo_written: number
      images_downloaded: number
      errors: string[]
    }>('/api/tasks/batch-rescrape', {
      method: 'POST',
      body: JSON.stringify({ task_ids, overwrite }),
    }),
  batchDeleteTasks: (task_ids: string[]) =>
    request<{
      ok: boolean
      deleted_count: number
      reverted_episodes_count: number
      cleared_seen_count: number
    }>('/api/tasks/batch-delete', { method: 'POST', body: JSON.stringify({ task_ids }) }),
  undoTask: (id: string) => request<{ ok: boolean }>(`/api/tasks/${id}/undo`, { method: 'POST' }),

  // 115 & Renamer
  getP115Quota: (refreshCloud = false) =>
    request<P115QuotaInfo>(
      refreshCloud ? '/api/p115/quota?refresh_cloud=true' : '/api/p115/quota',
    ),
  testP115: () =>
    request<{
      ok: boolean
      auth_mode: string
      staging_cid: string
      staging_relative_path: string
      user: Record<string, unknown>
    }>('/api/p115/test', { method: 'POST' }),
  updateP115Config: (body: Record<string, unknown>) =>
    request<{ ok: boolean; staging_cid: string; staging_relative_path: string }>(
      '/api/p115/config',
      { method: 'POST', body: JSON.stringify(body) },
    ),
  listP115Dirs: (cid = '0') =>
    request<{ ok: boolean; parent_cid: string; dirs: Array<{ cid: string; name: string }> }>(
      `/api/p115/dirs?cid=${encodeURIComponent(String(cid || '0'))}`,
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
  // Built-in Renamer: Naming Presets, Template Preview, Operations & TMDB Test
  getTemplateFields: () =>
    request<{
      categories: Array<{ key: string; label: string }>
      fields: TemplateFieldSpec[]
    }>('/api/renamer/fields'),
  previewTemplate: (body: {
    templates?: NamingPresetItem['templates'] | Record<string, unknown>
    options?: NamingPresetOptions | Record<string, unknown>
  }) =>
    request<{
      samples: Record<'episode' | 'special' | 'movie', TemplatePreviewSample>
      defaults: {
        templates: NamingPresetItem['templates']
        options: NamingPresetOptions
      }
    }>('/api/renamer/preview-template', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  listNamingPresets: () =>
    request<{ presets: NamingPresetItem[] }>('/api/renamer/naming-presets'),
  createNamingPreset: (body: {
    name: string
    library_profile?: string
    templates: NamingPresetItem['templates']
    options: NamingPresetOptions
  }) =>
    request<{ preset: NamingPresetItem }>('/api/renamer/naming-presets', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateNamingPreset: (
    id: string,
    body: {
      name: string
      library_profile?: string
      templates: NamingPresetItem['templates']
      options: NamingPresetOptions
    },
  ) =>
    request<{ preset: NamingPresetItem }>(`/api/renamer/naming-presets/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  deleteNamingPreset: (id: string) =>
    request<{ ok: boolean }>(`/api/renamer/naming-presets/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  setDefaultNamingPreset: (id: string) =>
    request<{ preset: NamingPresetItem }>(
      `/api/renamer/naming-presets/${encodeURIComponent(id)}/default`,
      { method: 'POST' },
    ),
  duplicateNamingPreset: (id: string) =>
    request<{ preset: NamingPresetItem }>(
      `/api/renamer/naming-presets/${encodeURIComponent(id)}/duplicate`,
      { method: 'POST' },
    ),
  exportNamingPresets: () =>
    request<{ version: number; naming_presets: unknown[] }>('/api/renamer/naming-presets/export'),
  importNamingPresets: (body: Record<string, unknown>) =>
    request<{ ok: boolean; imported_count: number; presets: NamingPresetItem[] }>(
      '/api/renamer/naming-presets/import',
      { method: 'POST', body: JSON.stringify(body) },
    ),
  listOperations: (status = '') =>
    request<{ operations: RenamerOperationRecord[] }>(
      `/api/renamer/operations?limit=200${status ? `&status=${encodeURIComponent(status)}` : ''}`,
    ),
  batchRescrapeOperations: (operation_ids: string[], overwrite = true) =>
    request<{
      ok: boolean
      requested_count: number
      rescraped_count: number
      skipped_count: number
      failed_count: number
      nfo_written: number
      images_downloaded: number
      errors: string[]
    }>('/api/renamer/operations/batch-rescrape', {
      method: 'POST',
      body: JSON.stringify({ operation_ids, overwrite }),
    }),
  batchUndoOperations: (operation_ids: string[]) =>
    request<{
      ok: boolean
      requested_count: number
      undone_count: number
      skipped_count: number
      failed_count: number
      errors: string[]
    }>('/api/renamer/operations/batch-undo', {
      method: 'POST',
      body: JSON.stringify({ operation_ids }),
    }),
  batchDeleteOperations: (operation_ids: string[]) =>
    request<{
      ok: boolean
      deleted_count: number
    }>('/api/renamer/operations/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ operation_ids }),
    }),
  getOperation: (id: string) =>
    request<{ operation: RenamerOperationRecord }>(
      `/api/renamer/operations/${encodeURIComponent(id)}`,
    ),
  undoOperation: (id: string) =>
    request<{
      operation_id: string
      status: string
      message: string
      counts: Record<string, number>
    }>(`/api/renamer/operations/${encodeURIComponent(id)}/undo`, { method: 'POST' }),
  rescrapeOperation: (id: string, overwrite = true) =>
    request<{
      operation_id: string
      scrape: Record<string, unknown>
      message: string
    }>(`/api/renamer/operations/${encodeURIComponent(id)}/rescrape`, {
      method: 'POST',
      body: JSON.stringify({ overwrite }),
    }),
  deleteOperation: (id: string) =>
    request<{ ok: boolean }>(`/api/renamer/operations/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  testTmdb: (api_key = '') =>
    request<{ ok: boolean; message?: string; detail?: string; proxy?: boolean; tmdb?: Record<string, unknown> }>(
      '/api/renamer/test-tmdb',
      { method: 'POST', body: JSON.stringify({ api_key }) },
    ),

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
