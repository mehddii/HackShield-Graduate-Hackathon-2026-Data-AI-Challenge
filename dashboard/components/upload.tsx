"use client"

import { X } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { maxAttachmentBytes, readBundle, stageLabels } from "./claims"
import type { Bundle, ClaimDraft, Failure } from "./claims"
import ClaimFields, { prepareNewClaim } from "./claim-fields"

export default function Upload({
  submit, onClose, draft, mode,
}: {
  submit: (bundle: Bundle, files: Record<string, File>, signal: AbortSignal) => Promise<Failure | undefined>
  onClose: () => void
  draft?: ClaimDraft
  mode: "new" | "bundle"
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const bundleRead = useRef(0)
  const controller = useRef<AbortController | null>(null)
  const [bundle, setBundle] = useState<Bundle | undefined>(draft?.bundle)
  const [files, setFiles] = useState<Record<string, File>>(draft?.files ?? {})
  const [failure, setFailure] = useState<Failure>()
  const [reading, setReading] = useState(false)
  const [busy, setBusy] = useState(false)
  const enteringClaim = mode === "new"
  const title = enteringClaim ? "New claim" : "Upload claim"

  useEffect(() => {
    dialog.current?.showModal()
    return () => controller.current?.abort()
  }, [])

  async function selectBundle(file?: File) {
    const readingId = ++bundleRead.current
    setBundle(undefined)
    setFiles({})
    setFailure(undefined)
    setReading(Boolean(file))
    if (!file) return
    try {
      const nextBundle = await readBundle(file)
      if (readingId === bundleRead.current) setBundle(nextBundle)
    } catch (error) {
      if (readingId === bundleRead.current) {
        const text = error instanceof SyntaxError ? "The bundle must be valid JSON." : (error as Error).message
        setFailure({ text, stages: [] })
      }
    } finally {
      if (readingId === bundleRead.current) setReading(false)
    }
  }

  return (
    <dialog className="upload-dialog" aria-labelledby="claim-dialog-title" ref={dialog} onCancel={(event) => { event.preventDefault(); onClose() }}>
      <form onSubmit={async (event) => {
        event.preventDefault()
        if (controller.current || (!enteringClaim && !bundle)) return
        const input = enteringClaim ? new FormData(event.currentTarget) : undefined
        const uploads = Object.values(files)
        if (uploads.some((file) => file.size > maxAttachmentBytes) ||
            uploads.reduce((sum, file) => sum + file.size, 0) > 4 * maxAttachmentBytes) {
          setFailure({ text: "Attachments must be at most 20 MiB each and 80 MiB in total.", stages: [] })
          return
        }
        const attempt = new AbortController()
        controller.current = attempt
        setBusy(true)
        setFailure(undefined)
        try {
          const prepared = input ? await prepareNewClaim(input) : bundle ? { bundle, files } : undefined
          if (!prepared || attempt.signal.aborted) return
          const error = await submit(prepared.bundle, prepared.files, attempt.signal)
          if (error) setFailure(error)
        } catch (error) {
          if (!attempt.signal.aborted) {
            setFailure({ text: error instanceof Error ? error.message : "Could not prepare this claim.", stages: [] })
          }
        } finally {
          controller.current = null
          setBusy(false)
        }
      }}>
        <header className="split"><h2 id="claim-dialog-title">{title}</h2><button type="button" className="icon" onClick={onClose} aria-label={enteringClaim ? "Close claim form" : "Close upload form"}><X className="ui-icon" aria-hidden="true" /></button></header>
        <div className="upload-body">
          {enteringClaim ? <ClaimFields busy={busy} /> : <>
            <label className="field">
              <strong>Claim bundle (.json)</strong>
              <input type="file" accept=".json,application/json" disabled={busy}
                onChange={(event) => void selectBundle(event.target.files?.[0])} />
              {bundle && <small className="mono">{bundle.file.name}</small>}
            </label>
            {bundle && bundle.attachments.length > 0 && (
              <fieldset disabled={busy}>
                <legend>Manifest attachments</legend>
                <p className="muted">Attach each file to its declared path. Missing files are checked by VeriClaim.</p>
                {bundle.attachments.map(({ path }) => (
                  <label className="field" key={path}>
                    <span className="mono">{path}</span>
                    <input type="file" onChange={({ target }) => {
                      const file = target.files?.[0]
                      setFiles((current) => {
                        if (file) return { ...current, [path]: file }
                        const next = { ...current }
                        delete next[path]
                        return next
                      })
                    }} />
                    {Object.hasOwn(files, path) && <small>Selected: {files[path].name}</small>}
                  </label>
                ))}
              </fieldset>
            )}
          </>}
          {failure && (
            <div className="error" role="alert">
              {failure.text}
              {failure.stages.length > 0 && <ul>{failure.stages.map((stage) =>
                <li key={stage.stage}>{stageLabels[stage.stage] ?? stage.stage} · {stage.status}{stage.detail && ` · ${stage.detail}`}</li>,
              )}</ul>}
            </div>
          )}
          {busy && <p role="status">VeriClaim is processing the claim…</p>}
        </div>
        <footer className="split">
          <button type="button" className="button" onClick={onClose}>Cancel</button>
          <button type="submit" className="button primary" disabled={(!enteringClaim && !bundle) || busy || reading}>Evaluate claim</button>
        </footer>
      </form>
    </dialog>
  )
}
