import { useEffect, useMemo, useRef, useState } from 'react'
import { Plus, Search, Trash2, X } from 'lucide-react'

export type TagTone = 'sky' | 'indigo' | 'emerald' | 'amber' | 'fuchsia' | 'rose'

export interface TagSuggestion {
  value: string
  aliases?: string[]
  badge?: string
  pinyin?: string
  initials?: string
}

const TONE_STYLES: Record<
  TagTone,
  {
    pill: string
    rank: string
    removeBtn: string
    dropRing: string
    inputBorder: string
    activeOption: string
  }
> = {
  sky: {
    pill: 'border-sky-500/25 bg-slate-900/95 text-sky-400 hover:border-sky-400/50',
    rank: 'text-sky-500/75',
    removeBtn: 'text-sky-400/75 hover:bg-sky-500/20 hover:text-sky-200',
    dropRing: 'ring-2 ring-sky-400 border-sky-400',
    inputBorder: 'border-sky-500/60',
    activeOption: 'bg-sky-500/20 text-sky-200 border-sky-500/40',
  },
  indigo: {
    pill: 'border-indigo-500/25 bg-slate-900/95 text-indigo-300 hover:border-indigo-400/50',
    rank: 'text-indigo-400/75',
    removeBtn: 'text-indigo-300/75 hover:bg-indigo-500/20 hover:text-indigo-100',
    dropRing: 'ring-2 ring-indigo-400 border-indigo-400',
    inputBorder: 'border-indigo-500/60',
    activeOption: 'bg-indigo-500/20 text-indigo-200 border-indigo-500/40',
  },
  emerald: {
    pill: 'border-emerald-500/25 bg-slate-900/95 text-emerald-300 hover:border-emerald-400/50',
    rank: 'text-emerald-400/75',
    removeBtn: 'text-emerald-300/75 hover:bg-emerald-500/20 hover:text-emerald-100',
    dropRing: 'ring-2 ring-emerald-400 border-emerald-400',
    inputBorder: 'border-emerald-500/60',
    activeOption: 'bg-emerald-500/20 text-emerald-200 border-emerald-500/40',
  },
  amber: {
    pill: 'border-amber-500/25 bg-slate-900/95 text-amber-300 hover:border-amber-400/50',
    rank: 'text-amber-400/75',
    removeBtn: 'text-amber-300/75 hover:bg-amber-500/20 hover:text-amber-100',
    dropRing: 'ring-2 ring-amber-400 border-amber-400',
    inputBorder: 'border-amber-500/60',
    activeOption: 'bg-amber-500/20 text-amber-200 border-amber-500/40',
  },
  fuchsia: {
    pill: 'border-fuchsia-500/25 bg-slate-900/95 text-fuchsia-300 hover:border-fuchsia-400/50',
    rank: 'text-fuchsia-400/75',
    removeBtn: 'text-fuchsia-300/75 hover:bg-fuchsia-500/20 hover:text-fuchsia-100',
    dropRing: 'ring-2 ring-fuchsia-400 border-fuchsia-400',
    inputBorder: 'border-fuchsia-500/60',
    activeOption: 'bg-fuchsia-500/20 text-fuchsia-200 border-fuchsia-500/40',
  },
  rose: {
    pill: 'border-rose-500/25 bg-slate-900/95 text-rose-300 hover:border-rose-400/50',
    rank: 'text-rose-400/75',
    removeBtn: 'text-rose-300/75 hover:bg-rose-500/20 hover:text-rose-100',
    dropRing: 'ring-2 ring-rose-400 border-rose-400',
    inputBorder: 'border-rose-500/60',
    activeOption: 'bg-rose-500/20 text-rose-200 border-rose-500/40',
  },
}

function normKey(raw: string): string {
  return (raw || '').trim().toLowerCase().replace(/[\s_-]+/g, '')
}

function splitTokens(raw: string): string[] {
  return raw
    .split(/[,，\n]/)
    .map((s) => s.trim())
    .filter(Boolean)
}

function scoreSuggestion(s: TagSuggestion, rawQuery: string): number {
  const q = rawQuery.trim().toLowerCase()
  if (!q) return 1
  const qCompact = q.replace(/\s+/g, '')
  const valLow = s.value.toLowerCase()
  const aliasesLow = (s.aliases || []).map((a) => a.toLowerCase())
  const pyTokens = (s.pinyin || '').toLowerCase().split(/\s+/).filter(Boolean)
  const initTokens = (s.initials || '').toLowerCase().split(/\s+/).filter(Boolean)

  if (valLow === q || aliasesLow.includes(q)) return 100
  if (valLow.startsWith(q) || aliasesLow.some((a) => a.startsWith(q))) return 90
  if (initTokens.some((it) => it.startsWith(qCompact))) return 85
  if (pyTokens.some((py) => py.startsWith(qCompact))) return 80
  if (valLow.includes(q) || aliasesLow.some((a) => a.includes(q))) return 70
  if (initTokens.some((it) => it.includes(qCompact))) return 60
  if (pyTokens.some((py) => py.includes(qCompact))) return 50
  return 0
}

export interface TagListInputProps {
  value: string[]
  onChange: (next: string[]) => void
  placeholder?: string
  emptyText?: string
  tone?: TagTone
  sortable?: boolean
  showRank?: boolean
  disabled?: boolean
  suggestions?: TagSuggestion[]
  /** Extra already-selected values from a sibling field (e.g. preferred vs fallback) to hide from suggestions */
  excludeValues?: string[]
}

export function TagListInput({
  value,
  onChange,
  placeholder = '输入名称或拼音筛选，回车添加...',
  emptyText = '点击 + 添加标签',
  tone = 'sky',
  sortable = true,
  showRank = false,
  disabled = false,
  suggestions = [],
  excludeValues = [],
}: TagListInputProps) {
  const items = value || []
  const style = TONE_STYLES[tone]

  const [adding, setAdding] = useState(false)
  const [draft, setDraft] = useState('')
  const [highlightIdx, setHighlightIdx] = useState(0)
  const [editingIdx, setEditingIdx] = useState<number | null>(null)
  const [editDraft, setEditDraft] = useState('')
  const [dragIdx, setDragIdx] = useState<number | null>(null)
  const [overIdx, setOverIdx] = useState<number | null>(null)

  const containerRef = useRef<HTMLDivElement>(null)
  const addInputRef = useRef<HTMLInputElement>(null)
  const editInputRef = useRef<HTMLInputElement>(null)

  // Map any alias -> canonical name so picking/typing an alias merges seamlessly and hides duplicates
  const aliasToCanonical = useMemo(() => {
    const map = new Map<string, string>()
    for (const s of suggestions) {
      map.set(normKey(s.value), s.value)
      for (const a of s.aliases || []) {
        if (a) map.set(normKey(a), s.value)
      }
    }
    return map
  }, [suggestions])

  const selectedCanonicalSet = useMemo(() => {
    const set = new Set<string>()
    for (const x of [...items, ...excludeValues]) {
      const k = normKey(x)
      if (!k) continue
      set.add(k)
      const canon = aliasToCanonical.get(k)
      if (canon) set.add(normKey(canon))
    }
    return set
  }, [items, excludeValues, aliasToCanonical])

  const filteredSuggestions = useMemo(() => {
    if (!suggestions.length) return []
    const unselected = suggestions.filter((s) => {
      if (selectedCanonicalSet.has(normKey(s.value))) return false
      if ((s.aliases || []).some((a) => selectedCanonicalSet.has(normKey(a)))) return false
      return true
    })
    const q = draft.trim()
    if (!q) return unselected.slice(0, 40)
    return unselected
      .map((s) => ({ s, score: scoreSuggestion(s, q) }))
      .filter((x) => x.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 30)
      .map((x) => x.s)
  }, [suggestions, selectedCanonicalSet, draft])

  useEffect(() => {
    setHighlightIdx(0)
  }, [draft, filteredSuggestions.length])

  useEffect(() => {
    if (adding) addInputRef.current?.focus()
  }, [adding])

  useEffect(() => {
    if (editingIdx !== null) {
      editInputRef.current?.focus()
      editInputRef.current?.select()
    }
  }, [editingIdx])

  // Close popover & commit draft when clicking outside the component
  useEffect(() => {
    if (!adding) return
    function onDocMouseDown(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        commitAdd(draft, false)
      }
    }
    document.addEventListener('mousedown', onDocMouseDown)
    return () => document.removeEventListener('mousedown', onDocMouseDown)
  }, [adding, draft, items])

  function commitAdd(raw: string, keepOpen: boolean) {
    const tokens = splitTokens(raw)
    if (tokens.length > 0) {
      const existingCanon = new Set(
        items.map((x) => normKey(aliasToCanonical.get(normKey(x)) || x)),
      )
      const toAppend: string[] = []
      for (const t of tokens) {
        const canonical = aliasToCanonical.get(normKey(t)) || t
        const key = normKey(canonical)
        if (key && !existingCanon.has(key)) {
          existingCanon.add(key)
          toAppend.push(canonical)
        }
      }
      if (toAppend.length > 0) {
        onChange([...items, ...toAppend])
      }
    }
    setDraft('')
    if (!keepOpen) setAdding(false)
    else addInputRef.current?.focus()
  }

  function removeAt(idx: number) {
    if (disabled) return
    onChange(items.filter((_, i) => i !== idx))
  }

  function commitEdit(idx: number) {
    const trimmed = editDraft.trim()
    setEditingIdx(null)
    if (!trimmed) {
      removeAt(idx)
      return
    }
    const canonical = aliasToCanonical.get(normKey(trimmed)) || trimmed
    if (canonical === items[idx]) return
    const next = [...items]
    next[idx] = canonical
    const seen = new Set<string>()
    onChange(
      next.filter((x) => {
        const k = normKey(aliasToCanonical.get(normKey(x)) || x)
        if (seen.has(k)) return false
        seen.add(k)
        return true
      }),
    )
  }

  function handleDrop(targetIdx: number) {
    if (dragIdx === null || dragIdx === targetIdx || disabled) {
      setDragIdx(null)
      setOverIdx(null)
      return
    }
    const next = [...items]
    const [moved] = next.splice(dragIdx, 1)
    next.splice(targetIdx, 0, moved)
    onChange(next)
    setDragIdx(null)
    setOverIdx(null)
  }

  const showDropdown = adding && suggestions.length > 0

  return (
    <div ref={containerRef} className="relative mt-1">
      <div
        className={`flex min-h-[42px] flex-wrap items-center gap-1.5 rounded-xl border border-slate-700/90 bg-slate-950/90 px-2.5 py-2 transition ${
          disabled ? 'opacity-50 pointer-events-none' : 'focus-within:border-slate-500'
        }`}
      >
        {items.map((tag, idx) => {
          const isDragging = dragIdx === idx
          const isOver = overIdx === idx && dragIdx !== null && dragIdx !== idx
          const isEditing = editingIdx === idx

          if (isEditing) {
            return (
              <input
                key={`edit-${idx}`}
                ref={editInputRef}
                value={editDraft}
                onChange={(e) => setEditDraft(e.target.value)}
                onBlur={() => commitEdit(idx)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    commitEdit(idx)
                  } else if (e.key === 'Escape') {
                    e.preventDefault()
                    setEditingIdx(null)
                  }
                }}
                className={`h-7 w-36 rounded-lg border bg-slate-900 px-2 text-xs text-white focus:outline-none ${style.inputBorder}`}
              />
            )
          }

          return (
            <span
              key={`${tag}-${idx}`}
              draggable={sortable && !disabled}
              onDragStart={(e) => {
                setDragIdx(idx)
                e.dataTransfer.effectAllowed = 'move'
                e.dataTransfer.setData('text/plain', String(idx))
              }}
              onDragOver={(e) => {
                if (!sortable || dragIdx === null) return
                e.preventDefault()
                e.dataTransfer.dropEffect = 'move'
                if (overIdx !== idx) setOverIdx(idx)
              }}
              onDragLeave={() => {
                if (overIdx === idx) setOverIdx(null)
              }}
              onDrop={(e) => {
                e.preventDefault()
                handleDrop(idx)
              }}
              onDragEnd={() => {
                setDragIdx(null)
                setOverIdx(null)
              }}
              onDoubleClick={() => {
                if (disabled) return
                setEditingIdx(idx)
                setEditDraft(tag)
              }}
              title={sortable ? '拖动调整顺序，双击编辑' : '双击编辑'}
              className={`group inline-flex select-none items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                style.pill
              } ${sortable ? 'cursor-grab active:cursor-grabbing' : ''} ${
                isDragging ? 'opacity-40 scale-95' : ''
              } ${isOver ? style.dropRing : ''}`}
            >
              {showRank && (
                <span className={`font-mono text-[10px] ${style.rank}`}>{idx + 1}</span>
              )}
              <span className="max-w-[200px] truncate">{tag}</span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  removeAt(idx)
                }}
                onMouseDown={(e) => e.stopPropagation()}
                className={`inline-flex h-4 w-4 items-center justify-center rounded transition ${style.removeBtn}`}
                title={`移除 ${tag}`}
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          )
        })}

        {adding ? (
          <input
            ref={addInputRef}
            value={draft}
            onChange={(e) => {
              const val = e.target.value
              if (val.includes(',') || val.includes('，') || val.includes('\n')) {
                commitAdd(val, true)
              } else {
                setDraft(val)
              }
            }}
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown' && filteredSuggestions.length > 0) {
                e.preventDefault()
                setHighlightIdx((prev) => (prev + 1) % filteredSuggestions.length)
              } else if (e.key === 'ArrowUp' && filteredSuggestions.length > 0) {
                e.preventDefault()
                setHighlightIdx(
                  (prev) => (prev - 1 + filteredSuggestions.length) % filteredSuggestions.length,
                )
              } else if (e.key === 'Enter') {
                e.preventDefault()
                if (draft.trim()) {
                  // If user typed a filter that matches suggestions and pressed Enter on highlighted item
                  const picked = filteredSuggestions[highlightIdx]
                  const exactCustom = !picked || normKey(picked.value) === normKey(draft)
                  if (picked && !exactCustom && scoreSuggestion(picked, draft) >= 50) {
                    commitAdd(picked.value, true)
                  } else {
                    commitAdd(draft, true)
                  }
                } else {
                  setAdding(false)
                }
              } else if (e.key === 'Escape') {
                e.preventDefault()
                setDraft('')
                setAdding(false)
              } else if (e.key === 'Backspace' && !draft && items.length > 0) {
                e.preventDefault()
                removeAt(items.length - 1)
              }
            }}
            placeholder={placeholder}
            className={`h-7 min-w-[150px] flex-1 max-w-[260px] rounded-lg border bg-slate-900 px-2.5 text-xs text-white placeholder-slate-500 focus:outline-none ${style.inputBorder}`}
          />
        ) : (
          <button
            type="button"
            onClick={() => setAdding(true)}
            className="inline-flex h-7 w-7 items-center justify-center rounded-full border border-slate-700/80 bg-slate-900/90 text-slate-300 transition hover:border-slate-500 hover:bg-slate-800 hover:text-white"
            title={placeholder}
          >
            <Plus className="h-3.5 w-3.5" />
          </button>
        )}

        {items.length > 0 && (
          <button
            type="button"
            onClick={() => onChange([])}
            className="inline-flex h-7 w-7 items-center justify-center rounded-full border border-rose-500/25 bg-slate-900/90 text-rose-400 transition hover:border-rose-500/50 hover:bg-rose-500/15 hover:text-rose-300"
            title="清空全部标签"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}

        {items.length === 0 && !adding && (
          <span
            onClick={() => setAdding(true)}
            className="cursor-pointer pl-1 text-[11px] text-slate-500 hover:text-slate-400"
          >
            {emptyText}
          </span>
        )}
      </div>

      {/* Pinyin-searchable Suggestion Popover (shows ONLY unselected candidates) */}
      {showDropdown && (
        <div className="absolute left-0 right-0 top-full z-[65] mt-1.5 overflow-hidden rounded-xl border border-slate-700 bg-slate-900/98 shadow-2xl backdrop-blur-md">
          <div className="flex items-center justify-between border-b border-slate-800 px-3 py-1.5 text-[11px] text-slate-400">
            <span className="inline-flex items-center gap-1">
              <Search className="h-3 w-3 text-slate-500" />
              {draft.trim()
                ? `筛选「${draft.trim()}」· 命中 ${filteredSuggestions.length} 项（支持拼音/首字母/别名）`
                : `点选快速添加（剩余未选 ${filteredSuggestions.length} 项，支持输入拼音筛选）`}
            </span>
            <button
              type="button"
              onMouseDown={(e) => {
                e.preventDefault()
                setDraft('')
                setAdding(false)
              }}
              className="text-slate-500 hover:text-slate-200"
            >
              完成
            </button>
          </div>

          {filteredSuggestions.length > 0 ? (
            <div className="flex max-h-52 flex-wrap gap-1.5 overflow-y-auto p-2.5">
              {filteredSuggestions.map((s, idx) => {
                const isHighlighted = idx === highlightIdx && Boolean(draft.trim())
                return (
                  <button
                    key={s.value}
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault()
                      commitAdd(s.value, true)
                    }}
                    onMouseEnter={() => setHighlightIdx(idx)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-left text-xs transition ${
                      isHighlighted
                        ? style.activeOption
                        : 'border-slate-800 bg-slate-950/80 text-slate-200 hover:border-slate-600 hover:bg-slate-800'
                    }`}
                  >
                    <span className="font-medium">{s.value}</span>
                    {s.aliases && s.aliases.length > 0 && (
                      <span className="max-w-[120px] truncate text-[10px] text-slate-400">
                        {s.aliases[0]}
                      </span>
                    )}
                    {s.badge && (
                      <span className="rounded bg-slate-800/90 px-1 py-0.2 text-[9px] text-slate-400">
                        {s.badge}
                      </span>
                    )}
                  </button>
                )
              })}
            </div>
          ) : (
            <div className="px-3 py-3 text-xs text-slate-400">
              {draft.trim() ? (
                <button
                  type="button"
                  onMouseDown={(e) => {
                    e.preventDefault()
                    commitAdd(draft, true)
                  }}
                  className="text-indigo-300 hover:underline"
                >
                  未找到预设项 — 按回车直接添加自定义「{draft.trim()}」
                </button>
              ) : (
                <span>常见候选已全部选中，可直接输入自定义名称后回车添加</span>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
