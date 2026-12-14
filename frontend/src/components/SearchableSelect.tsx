import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, Search, X } from 'lucide-react'

export interface SearchableOption {
  value: string
  label: string
  badge?: string
  sublabel?: string
  keywords?: string[]
}

export interface SearchableSelectProps {
  value: string
  onChange: (value: string) => void
  options: SearchableOption[]
  placeholder?: string
  emptyOptionLabel?: string
  allowCustom?: boolean
  customActionPrefix?: string
  emptyResultText?: string
  className?: string
  disabled?: boolean
}

interface MenuCoords {
  top?: number
  bottom?: number
  left: number
  width: number
  maxHeight: number
}

export function SearchableSelect({
  value,
  onChange,
  options,
  placeholder = '选择或输入关键词联想...',
  emptyOptionLabel,
  allowCustom = false,
  customActionPrefix = '按输入筛选',
  emptyResultText = '无匹配项',
  className = 'w-64',
  disabled = false,
}: SearchableSelectProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [highlightIdx, setHighlightIdx] = useState(0)
  const [coords, setCoords] = useState<MenuCoords | null>(null)

  const containerRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)

  const selectedOpt = useMemo(
    () => options.find((o) => o.value === value) || null,
    [options, value],
  )

  // Sync displayed input text when closed or value changes externally
  useEffect(() => {
    if (!open) {
      setQuery(selectedOpt ? selectedOpt.label : allowCustom ? value : '')
    }
  }, [value, selectedOpt, open, allowCustom])

  const trimmedQuery = query.trim()

  const filteredOptions = useMemo(() => {
    // When just opened with the currently selected label still in box, show full list so user can pick freely
    const isShowingSelectedLabel =
      selectedOpt && trimmedQuery.toLowerCase() === selectedOpt.label.trim().toLowerCase()
    if (!trimmedQuery || isShowingSelectedLabel) {
      return options
    }
    const low = trimmedQuery.toLowerCase()
    return options.filter((o) => {
      if (o.label.toLowerCase().includes(low)) return true
      if (o.value.toLowerCase().includes(low)) return true
      if (o.sublabel && o.sublabel.toLowerCase().includes(low)) return true
      if (o.badge && o.badge.toLowerCase().includes(low)) return true
      if (o.keywords && o.keywords.some((k) => k.toLowerCase().includes(low))) return true
      return false
    })
  }, [options, trimmedQuery, selectedOpt])

  const hasExactMatch = useMemo(() => {
    if (!trimmedQuery) return true
    const low = trimmedQuery.toLowerCase()
    return options.some(
      (o) => o.value.toLowerCase() === low || o.label.toLowerCase() === low,
    )
  }, [options, trimmedQuery])

  const showCustomAction = allowCustom && Boolean(trimmedQuery) && !hasExactMatch

  function updateCoords() {
    const el = containerRef.current
    if (!el) return
    const rect = el.getBoundingClientRect()
    const pad = 10
    const spaceBelow = window.innerHeight - rect.bottom - pad
    const spaceAbove = rect.top - pad
    const openUp = spaceBelow < 200 && spaceAbove > spaceBelow
    const maxHeight = Math.max(140, Math.min(300, openUp ? spaceAbove : spaceBelow))
    const width = Math.max(rect.width, 220)
    const maxLeft = Math.max(pad, window.innerWidth - width - pad)
    const left = Math.min(Math.max(pad, rect.left), maxLeft)
    setCoords(
      openUp
        ? { bottom: window.innerHeight - rect.top + 6, left, width, maxHeight }
        : { top: rect.bottom + 6, left, width, maxHeight },
    )
  }

  useLayoutEffect(() => {
    if (!open) return
    updateCoords()
    setHighlightIdx(0)
  }, [open, filteredOptions.length, showCustomAction])

  useEffect(() => {
    if (!open) return
    function onDocMouseDown(e: MouseEvent) {
      const target = e.target as Node
      if (containerRef.current?.contains(target)) return
      if (menuRef.current?.contains(target)) return
      closeAndCommit()
    }
    function onScroll(e: Event) {
      if (menuRef.current && e.target instanceof Node && menuRef.current.contains(e.target)) {
        return
      }
      updateCoords()
    }
    function onResize() {
      updateCoords()
    }
    document.addEventListener('mousedown', onDocMouseDown)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', onResize)
    return () => {
      document.removeEventListener('mousedown', onDocMouseDown)
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('resize', onResize)
    }
  }, [open, query, value, allowCustom, selectedOpt])

  function closeAndCommit() {
    setOpen(false)
    if (allowCustom) {
      const next = query.trim()
      if (next !== value) {
        onChange(next)
      }
    } else {
      setQuery(selectedOpt ? selectedOpt.label : '')
    }
  }

  function pickValue(nextVal: string) {
    const picked = options.find((o) => o.value === nextVal)
    setOpen(false)
    setQuery(picked ? picked.label : allowCustom ? nextVal : '')
    if (nextVal !== value) {
      onChange(nextVal)
    }
  }

  function handleClear(e: React.MouseEvent) {
    e.preventDefault()
    e.stopPropagation()
    setQuery('')
    setOpen(false)
    if (value !== '') {
      onChange('')
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'Escape') {
      e.preventDefault()
      setOpen(false)
      setQuery(selectedOpt ? selectedOpt.label : allowCustom ? value : '')
      inputRef.current?.blur()
      return
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      if (!open) {
        setOpen(true)
        return
      }
      const total = filteredOptions.length + (showCustomAction ? 1 : 0)
      if (total > 0) setHighlightIdx((prev) => (prev + 1) % total)
      return
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault()
      const total = filteredOptions.length + (showCustomAction ? 1 : 0)
      if (total > 0) setHighlightIdx((prev) => (prev - 1 + total) % total)
      return
    }
    if (e.key === 'Enter') {
      e.preventDefault()
      if (!open) {
        if (allowCustom) {
          const next = query.trim()
          if (next !== value) onChange(next)
        } else {
          setOpen(true)
        }
        return
      }
      if (showCustomAction && highlightIdx === 0) {
        pickValue(trimmedQuery)
        return
      }
      const optIdx = showCustomAction ? highlightIdx - 1 : highlightIdx
      const opt = filteredOptions[optIdx]
      if (opt) {
        pickValue(opt.value)
      } else if (allowCustom) {
        pickValue(trimmedQuery)
      }
    }
  }

  const hasValueOrQuery = Boolean(value || query)

  return (
    <div ref={containerRef} className={`relative inline-flex items-center ${className}`}>
      <div
        className={`flex w-full items-center gap-1.5 rounded-lg border bg-slate-950 px-2.5 py-1 text-xs transition ${
          open
            ? 'border-indigo-500 ring-2 ring-indigo-500/20'
            : 'border-slate-700 hover:border-indigo-500/60'
        } ${disabled ? 'opacity-50' : ''}`}
      >
        <Search className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        <input
          ref={inputRef}
          type="text"
          disabled={disabled}
          value={query}
          onFocus={() => {
            if (disabled) return
            setOpen(true)
            // Select text on focus so typing immediately replaces previous selection
            requestAnimationFrame(() => inputRef.current?.select())
          }}
          onClick={() => {
            if (!disabled && !open) setOpen(true)
          }}
          onChange={(e) => {
            setQuery(e.target.value)
            if (!open) setOpen(true)
            if (e.target.value === '' && value !== '') {
              onChange('')
            }
          }}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          className="min-w-0 flex-1 bg-transparent text-slate-100 placeholder-slate-500 focus:outline-none"
        />
        {hasValueOrQuery && !disabled && (
          <button
            type="button"
            tabIndex={-1}
            onMouseDown={(e) => e.preventDefault()}
            onClick={handleClear}
            title="清空"
            className="rounded p-0.5 text-slate-500 hover:bg-slate-800 hover:text-slate-200"
          >
            <X className="h-3 w-3" />
          </button>
        )}
        <button
          type="button"
          tabIndex={-1}
          disabled={disabled}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            if (disabled) return
            if (open) {
              closeAndCommit()
            } else {
              setOpen(true)
              inputRef.current?.focus()
            }
          }}
          className="text-slate-400 hover:text-slate-200"
        >
          <ChevronDown
            className={`h-3.5 w-3.5 transition-transform duration-150 ${
              open ? 'rotate-180 text-indigo-400' : ''
            }`}
          />
        </button>
      </div>

      {open &&
        coords &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            onClick={(e) => e.stopPropagation()}
            onMouseDown={(e) => e.stopPropagation()}
            style={{
              position: 'fixed',
              top: coords.top,
              bottom: coords.bottom,
              left: coords.left,
              width: coords.width,
              maxWidth: Math.min(440, window.innerWidth - 20),
              maxHeight: coords.maxHeight,
              zIndex: 90,
            }}
            className="overflow-y-auto rounded-xl border border-slate-700/90 bg-slate-900/95 p-1 shadow-2xl shadow-black/60 backdrop-blur-md"
          >
            {emptyOptionLabel && !trimmedQuery && (
              <button
                type="button"
                onClick={() => pickValue('')}
                className={`mb-0.5 flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                  value === ''
                    ? 'bg-indigo-600/25 font-medium text-indigo-200'
                    : 'text-slate-300 hover:bg-slate-800/80'
                }`}
              >
                <span className="truncate">{emptyOptionLabel}</span>
                {value === '' && <Check className="h-3.5 w-3.5 shrink-0 text-indigo-400" />}
              </button>
            )}

            {showCustomAction && (
              <button
                type="button"
                onMouseEnter={() => setHighlightIdx(0)}
                onClick={() => pickValue(trimmedQuery)}
                className={`mb-0.5 flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                  highlightIdx === 0
                    ? 'bg-indigo-600/30 text-indigo-100'
                    : 'text-indigo-300 hover:bg-slate-800/80'
                }`}
              >
                <span className="truncate">
                  {customActionPrefix}「<strong className="text-white">{trimmedQuery}</strong>」
                </span>
                <span className="shrink-0 text-[10px] text-indigo-400">回车</span>
              </button>
            )}

            {filteredOptions.map((opt, i) => {
              const rowIdx = showCustomAction ? i + 1 : i
              const isSelected = opt.value === value
              const isHighlighted = rowIdx === highlightIdx
              return (
                <button
                  key={`${opt.value}-${i}`}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onMouseEnter={() => setHighlightIdx(rowIdx)}
                  onClick={() => pickValue(opt.value)}
                  className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                    isSelected
                      ? 'bg-indigo-600/25 font-medium text-indigo-200'
                      : isHighlighted
                        ? 'bg-slate-800/90 text-white'
                        : 'text-slate-200 hover:bg-slate-800/80'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate">{opt.label}</div>
                    {opt.sublabel && (
                      <div className="truncate text-[10px] text-slate-400">{opt.sublabel}</div>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {opt.badge && (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
                        {opt.badge}
                      </span>
                    )}
                    {isSelected && <Check className="h-3.5 w-3.5 text-indigo-400" />}
                  </div>
                </button>
              )
            })}

            {filteredOptions.length === 0 && !showCustomAction && (
              <div className="px-3 py-4 text-center text-xs text-slate-500">
                {emptyResultText}
              </div>
            )}
          </div>,
          document.body,
        )}
    </div>
  )
}
