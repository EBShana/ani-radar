import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Check,
  Copy,
  Download,
  Edit3,
  FileCode2,
  Plus,
  Star,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { api, type NamingPresetItem, type NamingPresetOptions } from '../api'
import { useFeedback } from './FeedbackProvider'
import { Select } from './Select'

const DEFAULT_OPTIONS: NamingPresetOptions = {
  subtitle_mode: 'follow',
  auto_append_ext: true,
  auto_episode_padding: true,
  max_filename_bytes: 240,
  forbidden_chars: '<>:"/\\|?*',
  show_folder_template: '{series} ({year})',
  season_folder_template: 'Season {season:02}',
  specials_dir: 'Season 00',
  preserve_structure: false,
  movie_layout: 'folder',
  special_folder_suffix: '{name} {source_season}',
  default_season: 1,
  special_season_zero: true,
  ova_policy: 'move',
  special_video_policy: 'root',
  special_folder_conflict: 'season',
}

const DEFAULT_TEMPLATES: NamingPresetItem['templates'] = {
  episode: {
    pattern: '{series} - S{season:02}E{episode:02} [{resolution}] [v{version}]',
    output_mode: 'filename',
  },
  special: {
    pattern: '{series} - {source_season} {special_type}{special_no}[v{version}]',
    output_mode: 'filename',
  },
  movie: {
    pattern: '{series} ({year})',
    output_mode: 'filename',
  },
}

type ActiveTarget = 'episode' | 'special' | 'movie' | 'show_folder' | 'season_folder'

interface EditorState {
  name: string
  library_profile: string
  templates: NamingPresetItem['templates']
  options: NamingPresetOptions
}

export function NamingPresetsPanel() {
  const qc = useQueryClient()
  const { toast, confirmDialog } = useFeedback()
  const [editingId, setEditingId] = useState<string | 'new' | null>(null)
  const [form, setForm] = useState<EditorState>({
    name: '',
    library_profile: 'generic',
    templates: DEFAULT_TEMPLATES,
    options: DEFAULT_OPTIONS,
  })
  const [activeTarget, setActiveTarget] = useState<ActiveTarget>('episode')
  const [err, setErr] = useState('')
  const importInputRef = useRef<HTMLInputElement | null>(null)
  const templateInputRefs = useRef<Record<ActiveTarget, HTMLInputElement | null>>({
    episode: null,
    special: null,
    movie: null,
    show_folder: null,
    season_folder: null,
  })

  const presetsQuery = useQuery({
    queryKey: ['naming-presets'],
    queryFn: api.listNamingPresets,
  })

  const fieldsQuery = useQuery({
    queryKey: ['renamer-template-fields'],
    queryFn: api.getTemplateFields,
  })

  // Live debounced template preview while editor modal is open
  const [previewPayload, setPreviewPayload] = useState<{
    templates: NamingPresetItem['templates']
    options: NamingPresetOptions
  } | null>(null)

  useEffect(() => {
    if (editingId === null) return
    const timer = window.setTimeout(() => {
      setPreviewPayload({ templates: form.templates, options: form.options })
    }, 220)
    return () => window.clearTimeout(timer)
  }, [editingId, form.templates, form.options])

  const previewQuery = useQuery({
    queryKey: ['renamer-template-preview', previewPayload],
    queryFn: () =>
      api.previewTemplate({
        templates: previewPayload?.templates,
        options: previewPayload?.options,
      }),
    enabled: editingId !== null && previewPayload !== null,
  })

  const saveMut = useMutation({
    mutationFn: async () => {
      if (!form.name.trim()) throw new Error('请输入预设名称')
      const body = {
        name: form.name.trim(),
        library_profile: form.library_profile,
        templates: form.templates,
        options: form.options,
      }
      if (editingId === 'new') {
        return api.createNamingPreset(body)
      }
      return api.updateNamingPreset(editingId!, body)
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['naming-presets'] })
      toast.success(editingId === 'new' ? '已新建重命名模板预设' : '已保存重命名模板预设')
      setEditingId(null)
      setErr('')
    },
    onError: (e) => setErr(e instanceof Error ? e.message : String(e)),
  })

  const deleteMut = useMutation({
    mutationFn: api.deleteNamingPreset,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['naming-presets'] })
      toast.success('已删除重命名模板预设')
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : String(e)),
  })

  const setDefaultMut = useMutation({
    mutationFn: api.setDefaultNamingPreset,
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['naming-presets'] })
      toast.success(`已将「${res.preset.name}」设为默认重命名预设`)
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : String(e)),
  })

  const duplicateMut = useMutation({
    mutationFn: api.duplicateNamingPreset,
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['naming-presets'] })
      toast.success(`已复制预设「${res.preset.name}」`)
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : String(e)),
  })

  const importMut = useMutation({
    mutationFn: api.importNamingPresets,
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['naming-presets'] })
      toast.success(`成功导入 ${res.imported_count} 个重命名模板预设`)
    },
    onError: (e) => toast.error(`导入失败：${e instanceof Error ? e.message : String(e)}`),
  })

  function openNew() {
    setForm({
      name: '',
      library_profile: 'generic',
      templates: {
        episode: { ...DEFAULT_TEMPLATES.episode },
        special: { ...DEFAULT_TEMPLATES.special },
        movie: { ...DEFAULT_TEMPLATES.movie },
      },
      options: { ...DEFAULT_OPTIONS },
    })
    setActiveTarget('episode')
    setErr('')
    setEditingId('new')
  }

  function openEdit(p: NamingPresetItem) {
    setForm({
      name: p.name,
      library_profile: p.library_profile || 'generic',
      templates: {
        episode: { ...p.templates.episode },
        special: { ...p.templates.special },
        movie: { ...p.templates.movie },
      },
      options: { ...DEFAULT_OPTIONS, ...p.options },
    })
    setActiveTarget('episode')
    setErr('')
    setEditingId(p.id)
  }

  function updatePattern(kind: 'episode' | 'special' | 'movie', pattern: string) {
    setForm((prev) => ({
      ...prev,
      templates: {
        ...prev.templates,
        [kind]: { ...prev.templates[kind], pattern },
      },
    }))
  }

  function patchOpt<K extends keyof NamingPresetOptions>(key: K, val: NamingPresetOptions[K]) {
    setForm((prev) => ({
      ...prev,
      options: { ...prev.options, [key]: val },
    }))
  }

  function insertVariable(key: string) {
    const token = key === 'season' || key === 'episode' ? `{${key}:02}` : `{${key}}`
    const el = templateInputRefs.current[activeTarget]
    const cur =
      activeTarget === 'show_folder'
        ? form.options.show_folder_template
        : activeTarget === 'season_folder'
          ? form.options.season_folder_template
          : form.templates[activeTarget].pattern

    const start = el && typeof el.selectionStart === 'number' ? el.selectionStart : cur.length
    const end = el && typeof el.selectionEnd === 'number' ? el.selectionEnd : start
    const next = cur.slice(0, start) + token + cur.slice(end)
    const nextCursor = start + token.length

    if (activeTarget === 'show_folder') {
      patchOpt('show_folder_template', next)
    } else if (activeTarget === 'season_folder') {
      patchOpt('season_folder_template', next)
    } else {
      updatePattern(activeTarget, next)
    }

    window.requestAnimationFrame(() => {
      const targetEl = templateInputRefs.current[activeTarget]
      if (targetEl) {
        targetEl.focus()
        targetEl.setSelectionRange(nextCursor, nextCursor)
      }
    })
  }

  async function handleExport() {
    try {
      const data = await api.exportNamingPresets()
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'ani-radar-naming-presets.json'
      a.click()
      URL.revokeObjectURL(url)
      toast.success('已导出重命名模板预设 JSON')
    } catch (e) {
      toast.error(`导出失败：${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function handleImportFile(file: File | undefined) {
    if (!file) return
    try {
      const text = await file.text()
      const parsed = JSON.parse(text)
      importMut.mutate(parsed)
    } catch (e) {
      toast.error(`JSON 解析失败：${e instanceof Error ? e.message : String(e)}`)
    } finally {
      if (importInputRef.current) importInputRef.current.value = ''
    }
  }

  const presets = presetsQuery.data?.presets || []
  const fieldCategories = fieldsQuery.data?.categories || []
  const fields = fieldsQuery.data?.fields || []
  const samples = previewQuery.data?.samples

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/50 p-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-white">
            <FileCode2 className="h-4 w-4 text-cyan-400" />
            内置重命名模板预设
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            所有入库文件均由内置整理引擎基于已绑定的 Bangumi / TMDB ID 直接命名与排版。空变量（如无版本号或分辨率）会自动折叠括号，不留多余符号。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={handleExport}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <Download className="h-3.5 w-3.5" /> 导出
          </button>
          <button
            onClick={() => importInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <Upload className="h-3.5 w-3.5" /> 导入
          </button>
          <input
            ref={importInputRef}
            type="file"
            accept="application/json"
            className="hidden"
            onChange={(e) => handleImportFile(e.target.files?.[0])}
          />
          <button
            onClick={openNew}
            className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-cyan-500"
          >
            <Plus className="h-3.5 w-3.5" /> 新建重命名预设
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {presets.map((p) => (
          <div
            key={p.id}
            className={`flex h-full min-h-[250px] flex-col justify-between rounded-2xl border p-5 transition ${
              p.is_default
                ? 'border-cyan-500/60 bg-cyan-950/20'
                : 'border-slate-800 bg-slate-900/60'
            }`}
          >
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-base font-bold text-white">{p.name}</h3>
                {p.is_default && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-cyan-500/20 px-2 py-0.5 text-[11px] font-medium text-cyan-300">
                    <Star className="h-3 w-3 fill-cyan-400" /> 默认
                  </span>
                )}
                <span className="rounded-md bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-400">
                  {p.id}
                </span>
              </div>

              <div className="flex flex-wrap gap-1.5 text-xs">
                <span className="rounded-md bg-slate-800 px-2 py-0.5 text-slate-300">
                  目录: {p.options.preserve_structure ? '保持原结构' : `${p.options.show_folder_template} / ${p.options.season_folder_template}`}
                </span>
                <span className="rounded-md bg-slate-800 px-2 py-0.5 text-slate-300">
                  字幕: {p.options.subtitle_mode === 'follow' ? '跟随视频改名' : '保持原名'}
                </span>
                <span className="rounded-md bg-slate-800 px-2 py-0.5 text-slate-300">
                  特典目录: {p.options.special_video_policy === 'root' ? '整目录保留' : `抽入 ${p.options.specials_dir}`}
                </span>
              </div>

              <div className="space-y-1.5 rounded-xl bg-slate-950/60 p-3 text-xs">
                <div className="flex items-baseline gap-2">
                  <span className="w-12 shrink-0 text-slate-500">正片：</span>
                  <code className="truncate text-cyan-200">{p.templates.episode.pattern}</code>
                </div>
                <div className="flex items-baseline gap-2">
                  <span className="w-12 shrink-0 text-slate-500">特典：</span>
                  <code className="truncate text-slate-300">{p.templates.special.pattern}</code>
                </div>
                <div className="flex items-baseline gap-2">
                  <span className="w-12 shrink-0 text-slate-500">剧场版：</span>
                  <code className="truncate text-slate-300">{p.templates.movie.pattern}</code>
                </div>
              </div>
            </div>

            <div className="mt-4 flex items-center justify-between border-t border-slate-800/80 pt-3 text-xs">
              <div className="flex gap-1.5">
                <button
                  onClick={() => openEdit(p)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
                >
                  <Edit3 className="h-3.5 w-3.5" /> 编辑
                </button>
                <button
                  onClick={() => duplicateMut.mutate(p.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-300 hover:bg-slate-800"
                >
                  <Copy className="h-3.5 w-3.5" /> 复制
                </button>
              </div>
              <div className="flex items-center gap-1.5">
                {!p.is_default && (
                  <button
                    onClick={() => setDefaultMut.mutate(p.id)}
                    className="inline-flex items-center gap-1 rounded-lg bg-cyan-500/15 px-2.5 py-1.5 text-cyan-300 hover:bg-cyan-500/25"
                  >
                    <Check className="h-3.5 w-3.5" /> 设为默认
                  </button>
                )}
                <button
                  onClick={async () => {
                    const ok = await confirmDialog({
                      title: `确定删除重命名预设「${p.name}」吗？`,
                      description: '删除后引用它的订阅将回退到默认重命名预设。',
                      confirmText: '删除预设',
                      danger: true,
                    })
                    if (ok) deleteMut.mutate(p.id)
                  }}
                  className="rounded-lg bg-rose-500/15 p-1.5 text-rose-400 hover:bg-rose-500/25"
                  title="删除预设"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Create / Edit Modal (does NOT close on backdrop click to protect unsaved edits) */}
      {editingId !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="max-h-[92vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-6 space-y-5">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-white">
                {editingId === 'new' ? '新建重命名模板预设' : '编辑重命名模板预设'}
              </h2>
              <button
                onClick={() => setEditingId(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {err && (
              <div className="rounded-lg bg-rose-500/15 px-3 py-2 text-xs text-rose-300">{err}</div>
            )}

            <div className="text-sm">
              <label className="block">
                <span className="text-xs text-slate-400">预设名称 *</span>
                <input
                  value={form.name}
                  onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
                  placeholder="例如：Jellyfin 极简 / BD 保留压制组"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
            </div>

            {/* Filename Templates */}
            <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-cyan-300">
                  文件名模板（点击下方变量即可插入到当前聚焦的输入框）
                </span>
                <span className="text-[11px] text-slate-500">
                  当前插入目标：
                  <strong className="text-slate-300">
                    {activeTarget === 'episode'
                      ? '正片模板'
                      : activeTarget === 'special'
                        ? '特典模板'
                        : activeTarget === 'movie'
                          ? '剧场版模板'
                          : activeTarget === 'show_folder'
                            ? '作品目录格式'
                            : '季目录格式'}
                  </strong>
                </span>
              </div>

              <div className="space-y-2.5 text-sm">
                <label className="block">
                  <span className="text-xs text-slate-400">正片文件名模板</span>
                  <input
                    ref={(el) => {
                      templateInputRefs.current.episode = el
                    }}
                    value={form.templates.episode.pattern}
                    onFocus={() => setActiveTarget('episode')}
                    onChange={(e) => updatePattern('episode', e.target.value)}
                    className={`mt-1 w-full rounded-lg border bg-slate-900 px-3 py-2 font-mono text-xs text-white ${
                      activeTarget === 'episode' ? 'border-cyan-500' : 'border-slate-700'
                    }`}
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400">特典 / SP 文件名模板</span>
                  <input
                    ref={(el) => {
                      templateInputRefs.current.special = el
                    }}
                    value={form.templates.special.pattern}
                    onFocus={() => setActiveTarget('special')}
                    onChange={(e) => updatePattern('special', e.target.value)}
                    className={`mt-1 w-full rounded-lg border bg-slate-900 px-3 py-2 font-mono text-xs text-white ${
                      activeTarget === 'special' ? 'border-cyan-500' : 'border-slate-700'
                    }`}
                  />
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400">剧场版 / 电影文件名模板</span>
                  <input
                    ref={(el) => {
                      templateInputRefs.current.movie = el
                    }}
                    value={form.templates.movie.pattern}
                    onFocus={() => setActiveTarget('movie')}
                    onChange={(e) => updatePattern('movie', e.target.value)}
                    className={`mt-1 w-full rounded-lg border bg-slate-900 px-3 py-2 font-mono text-xs text-white ${
                      activeTarget === 'movie' ? 'border-cyan-500' : 'border-slate-700'
                    }`}
                  />
                </label>
              </div>

              {/* Clickable Variable Pills */}
              {fieldCategories.length > 0 && (
                <div className="space-y-1.5 border-t border-slate-800/80 pt-3">
                  {fieldCategories
                    .filter((cat) => cat.key !== 'reserved')
                    .map((cat) => {
                      const catFields = fields.filter((f) => f.category === cat.key)
                      if (catFields.length === 0) return null
                      return (
                        <div key={cat.key} className="flex flex-wrap items-center gap-1.5">
                          <span className="w-16 shrink-0 text-[11px] text-slate-500">
                            {cat.label}
                          </span>
                          {catFields.map((f) => (
                            <button
                              key={f.key}
                              type="button"
                              onMouseDown={(e) => e.preventDefault()}
                              onClick={() => insertVariable(f.key)}
                              title={`${f.label}（例：${f.example}）${f.description ? ` - ${f.description}` : ''}`}
                              className="rounded-md border border-slate-700/80 bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-cyan-300 hover:border-cyan-500 hover:bg-cyan-500/15"
                            >
                              {`{${f.key}}`} <span className="font-sans text-slate-400">{f.label}</span>
                            </button>
                          ))}
                        </div>
                      )
                    })}
                </div>
              )}
            </div>

            {/* Live Preview Card */}
            {samples && (
              <div className="space-y-2 rounded-xl border border-emerald-500/30 bg-emerald-950/15 p-4 text-xs">
                <div className="font-semibold text-emerald-300">实时效果预览</div>
                {(['episode', 'special', 'movie'] as const).map((kind) => {
                  const s = samples[kind]
                  const label = kind === 'episode' ? '正片' : kind === 'special' ? '特典' : '剧场版'
                  return (
                    <div key={kind} className="space-y-0.5">
                      <div className="flex items-start gap-2">
                        <span className="w-12 shrink-0 text-slate-400">{label}</span>
                        <code className="break-all text-emerald-200">{s.relative_path}</code>
                      </div>
                      {s.subtitle_example && (
                        <div className="flex items-start gap-2">
                          <span className="w-12 shrink-0 text-slate-500">字幕</span>
                          <code className="break-all text-slate-400">{s.subtitle_example}</code>
                        </div>
                      )}
                      {s.errors.length > 0 && (
                        <div className="pl-14 text-rose-400">错误：{s.errors.join('；')}</div>
                      )}
                      {s.warnings.length > 0 && (
                        <div className="pl-14 text-amber-300">提示：{s.warnings.join('；')}</div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}

            {/* Directory & Naming Layout Options */}
            <div className="grid grid-cols-1 gap-3.5 text-sm sm:grid-cols-2">
              <label className="block">
                <span className="text-xs text-slate-400">作品根目录文件夹格式</span>
                <input
                  ref={(el) => {
                    templateInputRefs.current.show_folder = el
                  }}
                  value={form.options.show_folder_template}
                  onFocus={() => setActiveTarget('show_folder')}
                  onChange={(e) => patchOpt('show_folder_template', e.target.value)}
                  className={`mt-1 w-full rounded-lg border bg-slate-950 px-3 py-2 font-mono text-xs text-white ${
                    activeTarget === 'show_folder' ? 'border-cyan-500' : 'border-slate-700'
                  }`}
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">季文件夹格式</span>
                <input
                  ref={(el) => {
                    templateInputRefs.current.season_folder = el
                  }}
                  value={form.options.season_folder_template}
                  onFocus={() => setActiveTarget('season_folder')}
                  onChange={(e) => patchOpt('season_folder_template', e.target.value)}
                  className={`mt-1 w-full rounded-lg border bg-slate-950 px-3 py-2 font-mono text-xs text-white ${
                    activeTarget === 'season_folder' ? 'border-cyan-500' : 'border-slate-700'
                  }`}
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">特典季目录名</span>
                <input
                  value={form.options.specials_dir}
                  onChange={(e) => patchOpt('specials_dir', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">外挂字幕处理方式</span>
                <Select
                  value={form.options.subtitle_mode}
                  onChange={(e) => patchOpt('subtitle_mode', e.target.value as 'follow' | 'keep')}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="follow">跟随对应视频重命名并保留语言后缀（推荐）</option>
                  <option value="keep">保持原文件名</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">特典文件夹（CDs/SPs/EXTRA）里的视频</span>
                <Select
                  value={form.options.special_video_policy}
                  onChange={(e) =>
                    patchOpt('special_video_policy', e.target.value as 'root' | 'season')
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="root">整个特典文件夹随作品搬走（内部不改名，推荐）</option>
                  <option value="season">抽进特典季目录并按特典模板改名</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">剧场版存放位置</span>
                <Select
                  value={form.options.movie_layout}
                  onChange={(e) => patchOpt('movie_layout', e.target.value as 'folder' | 'special')}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="folder">独立作品文件夹内</option>
                  <option value="special">按特典方式放进特典季目录</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">OVA 目录处理方式</span>
                <Select
                  value={form.options.ova_policy}
                  onChange={(e) => patchOpt('ova_policy', e.target.value as 'move' | 'ignore')}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="move">归入特典季目录并按模板命名</option>
                  <option value="ignore">原地跳过</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">多季同名素材文件夹撞名处理</span>
                <Select
                  value={form.options.special_folder_conflict}
                  onChange={(e) =>
                    patchOpt('special_folder_conflict', e.target.value as 'season' | 'merge')
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="season">加季号区分（如 CDs S01）</option>
                  <option value="merge">合并到同一个文件夹</option>
                </Select>
              </label>
            </div>

            <div className="flex flex-wrap gap-5 text-xs text-slate-300">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.options.auto_episode_padding}
                  onChange={(e) => patchOpt('auto_episode_padding', e.target.checked)}
                />
                超过 100 集自动补零对齐（E001–E180）
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.options.preserve_structure}
                  onChange={(e) => patchOpt('preserve_structure', e.target.checked)}
                />
                只重命名文件（保持原相对目录结构，不生成作品/季文件夹）
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.options.auto_append_ext}
                  onChange={(e) => patchOpt('auto_append_ext', e.target.checked)}
                />
                自动补全原扩展名
              </label>
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-800 pt-4">
              <button
                onClick={() => setEditingId(null)}
                className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
              >
                取消
              </button>
              <button
                onClick={() => saveMut.mutate()}
                disabled={saveMut.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                <Check className="h-3.5 w-3.5" />
                {saveMut.isPending ? '保存中...' : '保存预设'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
