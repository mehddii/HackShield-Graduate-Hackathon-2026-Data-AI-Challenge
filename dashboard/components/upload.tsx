"use client"

import { X } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { Bundle, Failure, readBundle, stageLabels } from "./claims"

const maxFileBytes = 20 * 1024 * 1024

export default function Upload({
  submit, onClose, draft,
}: {
  submit: (bundle: Bundle, files: Record<string, File>, signal: AbortSignal) => Promise<Failure | undefined>
  onClose: () => void
  draft?: { bundle: Bundle; files: Record<string, File> }
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const bundleRead = useRef(0)
  const controller = useRef<AbortController | null>(null)
  const [bundle, setBundle] = useState<Bundle | undefined>(draft?.bundle)
  const [files, setFiles] = useState<Record<string, File>>(draft?.files ?? {})
  const [failure, setFailure] = useState<Failure>()
  const [reading, setReading] = useState(false)
  const [busy, setBusy] = useState(false)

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
    <dialog className="upload-dialog" ref={dialog} onCancel={(event) => { event.preventDefault(); onClose() }}>
      <form onSubmit={async (event) => {
        event.preventDefault()
        if (!bundle || busy) return
        const uploads = Object.values(files)
        if (uploads.some((file) => file.size > maxFileBytes) ||
            uploads.reduce((sum, file) => sum + file.size, 0) > 4 * maxFileBytes) {
          setFailure({ text: "Attachments must be at most 20 MiB each and 80 MiB in total.", stages: [] })
          return
        }
        controller.current = new AbortController()
        setBusy(true)
        setFailure(undefined)
        const error = await submit(bundle, files, controller.current.signal)
        if (error) setFailure(error)
        setBusy(false)
      }}>
        <header className="split"><h2>Upload claim</h2><button type="button" className="icon" onClick={onClose} aria-label="Close upload form"><X className="ui-icon" aria-hidden="true" /></button></header>
        <div className="upload-body">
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
          <button type="submit" className="button primary" disabled={!bundle || busy || reading}>Evaluate claim</button>
        </footer>
      </form>
    </dialog>
  )
}
