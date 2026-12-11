"use client"

import { Plus, ScanText, Search, Upload as UploadIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { DecisionBadge, default as Review } from "./review"
import Evaluation from "./evaluation"
import Upload from "./upload"
import { sampleClaim, scannedSampleClaim } from "./sample"
import { routeLabels, score } from "./claims"
import type { Bundle, ClaimDraft, ClaimResult, Failure, Run } from "./claims"

const filters = ["All", "Automatic", "Review", "Fraud Review", "Declined"] as const
type Filter = typeof filters[number]
type UploadChoice = { mode: "new" | "bundle"; draft?: ClaimDraft }

export default function Dashboard() {
  const [view, setView] = useState<"Review" | "Evaluation">("Review")
  const [runs, setRuns] = useState<Run[]>([])
  const [activeId, setActiveId] = useState<number>()
  const [filter, setFilter] = useState<Filter>("All")
  const [query, setQuery] = useState("")
  const [upload, setUpload] = useState<UploadChoice>()
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<Failure>()
  const search = useRef<HTMLInputElement>(null)
  const nextId = useRef(0)
  const controller = useRef<AbortController | null>(null)
  const active = runs.find((run) => run.id === activeId)
  const visible = runs.filter(({ result: { decision }, bundle }) => {
    const matchesQuery = `${decision.claim_id} ${bundle.description}`.toLowerCase().includes(query.trim().toLowerCase())
    const matchesFilter = filter === "All" || filter === routeLabels[decision.route] ||
      (filter === "Declined" && decision.decision === "not_covered")
    return matchesQuery && matchesFilter
  })
  const activeIndex = visible.findIndex((run) => run.id === activeId)

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k" && !document.querySelector("dialog[open]")) {
        event.preventDefault()
        search.current?.focus()
      }
    }
    window.addEventListener("keydown", shortcut)
    return () => {
      window.removeEventListener("keydown", shortcut)
      controller.current?.abort()
    }
  }, [])

  async function evaluate(bundle: Bundle, files: Record<string, File>, signal: AbortSignal): Promise<Failure | undefined> {
    try {
      const form = new FormData()
      form.append("bundle", bundle.file)
      for (const [path, file] of Object.entries(files)) form.append("attachments", file, path)
      const response = await fetch("/api/claims", { method: "POST", body: form, signal })
      const result = await response.json()
      if (signal.aborted) return
      if (!response.ok || result.error || !result.decision) {
        const detail = typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail ?? "")
        return { text: `${result.error ?? `HTTP ${response.status}`}${detail ? ` · ${detail}` : ""}`, stages: result.stages ?? [] }
      }
      const run = { id: ++nextId.current, result: result as ClaimResult, bundle, files }
      setRuns((previous) => [run, ...previous])
      setActiveId(run.id)
      setFilter("All")
      setQuery("")
      setView("Review")
      setUpload(undefined)
      return undefined
    } catch {
      if (!signal.aborted) return { text: "Could not read a response from VeriClaim. Try again.", stages: [] }
    }
  }

  async function runDirect(action: (signal: AbortSignal) => Promise<ClaimDraft> | ClaimDraft) {
    if (controller.current) return
    const attempt = new AbortController()
    controller.current = attempt
    setBusy(true)
    setFailure(undefined)
    try {
      const { bundle, files } = await action(attempt.signal)
      setFailure(await evaluate(bundle, files, attempt.signal))
    } catch (error) {
      if (!attempt.signal.aborted) {
        setFailure({ text: error instanceof Error ? error.message : "Could not prepare the claim bundle.", stages: [] })
      }
    } finally {
      controller.current = null
      setBusy(false)
    }
  }

  function select(id: number) {
    setActiveId(id)
    setView("Review")
    setFailure(undefined)
  }

  function openUpload(mode: UploadChoice["mode"]) {
    setFailure(undefined)
    setUpload({ mode })
  }

  function rerunWithoutQuote() {
    if (!active) return
    const omit = new Set(active.bundle.attachments.filter((attachment) => attachment.role === "repair_quote").map(({ path }) => path))
    const files = Object.fromEntries(Object.entries(active.files).filter(([path]) => !omit.has(path)))
    void runDirect(() => ({ bundle: active.bundle, files }))
  }

  return <div className="console">
    <header className="topbar">
      <div className="brand"><img src="/cerno.png" alt="" width={29} height={29} /><strong>Cerno</strong></div>
      <nav className="segmented" aria-label="Console views">
        {(["Review", "Evaluation"] as const).map((name) =>
          <button key={name} aria-pressed={view === name} onClick={() => setView(name)}>{name}</button>)}
      </nav>
    </header>

    {(failure || busy) && <div className={failure ? "run-status error" : "run-status"} role={failure ? "alert" : "status"}>
      {failure?.text ?? "VeriClaim is processing the claim…"}
      {failure && failure.stages.length > 0 && <ul>{failure.stages.map((stage) => <li key={stage.stage}>
        {stage.stage} · {stage.status}{stage.detail && ` · ${stage.detail}`}
      </li>)}</ul>}
    </div>}
    <div className={`workspace ${view === "Evaluation" ? "evaluation-mode" : ""}`}>
      <aside className="queue" aria-label="Claims queue">
        <div className="row"><h2>Claims queue</h2><span className="queue-count mono">{runs.length}</span></div>
        <label className="search">
          <Search className="ui-icon" aria-hidden="true" /><input ref={search} type="search" placeholder="Search claims…" aria-label="Search claims"
            value={query} onChange={(event) => setQuery(event.target.value)} />
          <kbd>⌘ K</kbd>
        </label>
        <div className="filters" aria-label="Claim filters">
          {filters.map((name) => <button key={name} aria-pressed={filter === name} onClick={() => setFilter(name)}>{name}</button>)}
        </div>
        <div className="queue-list">
          {visible.map(({ id, result: { decision }, bundle }) =>
            <button className="queue-item" key={id} aria-current={id === activeId ? "true" : undefined} onClick={() => select(id)}>
              <span className="split"><strong className="mono">{decision.claim_id}</strong>
                <span className={`badge ${decision.route}`}>{routeLabels[decision.route]}</span></span>
              <span>{bundle.description || "Claim evaluation"}{runs.filter((run) => run.result.decision.claim_id === decision.claim_id).length > 1 && ` · Run ${id}`}</span>
              <span className="split"><DecisionBadge value={decision.decision} />
                <span className="mono muted">Review score {score(decision.fraud_score)}</span></span>
            </button>,
          )}
          {!visible.length && <p className="muted">{runs.length ? "No claims match this filter." : "No claims in this session."}</p>}
        </div>
        {active && <button className="button queue-upload" disabled={busy} onClick={() => void runDirect(scannedSampleClaim)}>
          <ScanText className="ui-icon" aria-hidden="true" /> Run scanned PDF sample
        </button>}
        <button className="button queue-upload" disabled={busy} onClick={() => openUpload("bundle")}><UploadIcon className="ui-icon" aria-hidden="true" /> Upload claim</button>
        <button className="button primary queue-upload" disabled={busy} onClick={() => openUpload("new")}><Plus className="ui-icon" aria-hidden="true" /> New claim</button>
      </aside>

      <div className="review-area" hidden={view !== "Review"}>
        <Review key={activeId ?? "empty"} run={active}
          move={(by) => { const next = visible[activeIndex + by]; if (next) select(next.id) }}
          hasPrevious={activeIndex > 0} hasNext={activeIndex >= 0 && activeIndex < visible.length - 1}
          onAdd={() => { if (active) setUpload({ mode: "bundle", draft: { bundle: active.bundle, files: active.files } }) }}
          onDegrade={rerunWithoutQuote} busy={busy} onNew={() => openUpload("new")}
          onSample={() => void runDirect(sampleClaim)} onScannedSample={() => void runDirect(scannedSampleClaim)} />
      </div>
      <div className="evaluation-area" hidden={view !== "Evaluation"}><Evaluation /></div>
    </div>
    {upload && <Upload mode={upload.mode} draft={upload.draft} submit={evaluate} onClose={() => setUpload(undefined)} />}
  </div>
}
