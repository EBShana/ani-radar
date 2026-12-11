import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react'

type ToastKind = 'success' | 'error' | 'info'

interface ToastItem {
  id: number
  kind: ToastKind
  message: string
}

export interface ConfirmOptions {
  title: string
  description?: string
  confirmText?: string
  cancelText?: string
  danger?: boolean
}

interface FeedbackContextValue {
  toast: {
    success: (message: string) => void
    error: (message: string) => void
    info: (message: string) => void
  }
  confirmDialog: (opts: ConfirmOptions) => Promise<boolean>
}

const FeedbackContext = createContext<FeedbackContextValue | null>(null)

export function FeedbackProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([])
  const nextIdRef = useRef(1)

  const [confirmState, setConfirmState] = useState<{
    opts: ConfirmOptions
    resolve: (v: boolean) => void
  } | null>(null)

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const pushToast = useCallback(
    (kind: ToastKind, message: string) => {
      if (!message) return
      const id = nextIdRef.current++
      setToasts((prev) => [...prev.slice(-4), { id, kind, message }])
      if (kind !== 'error') {
        window.setTimeout(() => dismissToast(id), 4500)
      }
    },
    [dismissToast],
  )

  const confirmDialog = useCallback((opts: ConfirmOptions) => {
    return new Promise<boolean>((resolve) => {
      setConfirmState({ opts, resolve })
    })
  }, [])

  const closeConfirm = useCallback(
    (result: boolean) => {
      if (!confirmState) return
      confirmState.resolve(result)
      setConfirmState(null)
    },
    [confirmState],
  )

  useEffect(() => {
    if (!confirmState) return
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') closeConfirm(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [confirmState, closeConfirm])

  const value: FeedbackContextValue = {
    toast: {
      success: (m) => pushToast('success', m),
      error: (m) => pushToast('error', m),
      info: (m) => pushToast('info', m),
    },
    confirmDialog,
  }

  return (
    <FeedbackContext.Provider value={value}>
      {children}

      {/* Floating Bottom-Right Toast Stack */}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[70] flex w-full max-w-sm flex-col gap-2 px-4 sm:px-0">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs shadow-xl backdrop-blur-md transition ${
              t.kind === 'success'
                ? 'border-emerald-500/40 bg-slate-900/95 text-emerald-200'
                : t.kind === 'error'
                  ? 'border-rose-500/50 bg-slate-950/95 text-rose-200'
                  : 'border-indigo-500/40 bg-slate-900/95 text-indigo-200'
            }`}
          >
            {t.kind === 'success' ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            ) : t.kind === 'error' ? (
              <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            ) : (
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-indigo-400" />
            )}
            <span className="flex-1 leading-relaxed break-words">{t.message}</span>
            <button
              onClick={() => dismissToast(t.id)}
              className="shrink-0 text-slate-400 hover:text-white"
              aria-label="关闭通知"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>

      {/* Unified Custom Confirm Dialog (does NOT close on outside backdrop click) */}
      {confirmState && (
        <div className="fixed inset-0 z-[80] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl">
            <div className="flex items-start gap-3">
              <div
                className={`rounded-xl p-2.5 ${
                  confirmState.opts.danger
                    ? 'bg-rose-500/15 text-rose-400'
                    : 'bg-indigo-500/15 text-indigo-400'
                }`}
              >
                <AlertTriangle className="h-5 w-5" />
              </div>
              <div className="min-w-0 flex-1">
                <h3 className="text-base font-bold text-white">{confirmState.opts.title}</h3>
                {confirmState.opts.description && (
                  <p className="mt-1 text-xs leading-relaxed text-slate-300">
                    {confirmState.opts.description}
                  </p>
                )}
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => closeConfirm(false)}
                className="rounded-lg border border-slate-700 px-4 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800"
              >
                {confirmState.opts.cancelText || '取消'}
              </button>
              <button
                onClick={() => closeConfirm(true)}
                className={`rounded-lg px-4 py-1.5 text-xs font-medium text-white ${
                  confirmState.opts.danger
                    ? 'bg-rose-600 hover:bg-rose-500'
                    : 'bg-indigo-600 hover:bg-indigo-500'
                }`}
              >
                {confirmState.opts.confirmText || '确认'}
              </button>
            </div>
          </div>
        </div>
      )}
    </FeedbackContext.Provider>
  )
}

export function useFeedback(): FeedbackContextValue {
  const ctx = useContext(FeedbackContext)
  if (!ctx) {
    throw new Error('useFeedback must be used within FeedbackProvider')
  }
  return ctx
}
