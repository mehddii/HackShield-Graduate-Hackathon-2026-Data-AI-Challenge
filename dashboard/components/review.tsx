"use client"

import {
  AudioLines, Check, ChevronLeft, ChevronRight, CircleCheck, CircleHelp, CircleX,
  Download, ExternalLink, FileText, Image, Info, Play, Plus, ScanText,
} from "lucide-react"
import { useEffect, useState } from "react"
import {
  decisionLabels, download, payout, readable, routeLabels, score, stageLabels,
} from "./claims"
import type { Evidence, Run } from "./claims"

export function DecisionBadge({ value }: { value: keyof typeof decisionLabels }) {
  const Icon = { covered: CircleCheck, undetermined: CircleHelp, not_covered: CircleX }[value]
  return <span className={`badge ${value}`}><Icon className="ui-icon" aria-hidden="true" /> {decisionLabels[value]}</span>
}

const previewTypes: Record<string, string> = {
  pdf: "application/pdf", svg: "image/svg+xml", png: "image/png",
  jpeg: "image/jpeg", jpg: "image/jpeg", webp: "image/webp",
  wav: "audio/wav", mp3: "audio/mpeg", ogg: "audio/ogg", m4a: "audio/mp4",
}

const sourceTabs = ["Source", "Image", "Audio"] as const
type SourceTab = typeof sourceTabs[number]
const sourceIcons = { Source: FileText, Image, Audio: AudioLines }
const sourceTab = (evidence: Evidence): SourceTab =>
  evidence.source_type === "image" ? "Image" : evidence.source_type === "audio" ? "Audio" : "Source"
const clauseId = (evidence: Evidence) => String(evidence.attributes.value)
const json = (value: unknown) => typeof value === "string" ? value : JSON.stringify(value, null, 2)

function AttachmentPreview({ file, type, anchor }: { file: File; type: string; anchor?: string }) {
  const [url, setUrl] = useState("")
  const [body, setBody] = useState("")
  useEffect(() => {
    let active = true
    if (type === "text") {
      void file.slice(0, 128 * 1024).text().then((value) => {
        if (active) setBody(value)
      }, () => { if (active) setBody("This file could not be opened.") })
      return () => { active = false }
    }
    const mime = Object.hasOwn(previewTypes, type) ? previewTypes[type] : undefined
    if (!mime) return
    const next = URL.createObjectURL(file.slice(0, file.size, mime))
    setUrl(next)
    return () => URL.revokeObjectURL(next)
  }, [file, type])

  if (type === "text") return <pre className="source-value">{body}{file.size > 128 * 1024 && "\n… Preview limited to 128 KiB."}</pre>
  if (!url) return <p className="muted">Preview is unavailable for this file type.</p>
  if (type === "pdf") {
    const page = /^page=([1-9]\d*)/.exec(anchor ?? "")?.[1]
    const source = page ? `${url}#page=${page}` : url
    return <>
      <a className="button compact pdf-open" href={source} target="_blank" rel="noopener noreferrer">
        <ExternalLink className="ui-icon" aria-hidden="true" /> Open PDF in new tab
      </a>
      <iframe className="pdf-preview" src={source} title="Repair quote PDF" />
    </>
  }
  if (["mp3", "m4a", "ogg", "wav"].includes(type)) return <audio controls src={url} />
  return <img className="preview-image" src={url} alt={file.name} />
}

function Sources({ run, selected, onSelect, tab, setTab }: {
  run?: Run; selected?: Evidence; onSelect: (item: Evidence) => void
  tab: SourceTab; setTab: (tab: SourceTab) => void
}) {
  const items = run?.result.evidence_store.evidences.filter((item) => sourceTab(item) === tab) ?? []
  const item = selected && sourceTab(selected) === tab ? selected : items[0]
  const [path, anchor] = item?.source_ref.split("#", 2) ?? []
  const file = run && Object.hasOwn(run.files, path) ? run.files[path] : undefined
  const declared = run?.bundle.attachments.find((attachment) => attachment.path === path)
  const extension = file?.name.split(".").at(-1)?.toLowerCase() ?? ""
  const type = declared?.type === "text" || declared?.type === "pdf" ? declared.type : extension

  return <aside className="sources" aria-label="Evidence source viewer">
    <div className="source-tabs" aria-label="Source type">
      {sourceTabs.map((name) => {
        const Icon = sourceIcons[name]
        return <button key={name} aria-pressed={name === tab} onClick={() => setTab(name)}>
          <Icon className="ui-icon" aria-hidden="true" /> {name}
        </button>
      })}
    </div>
    <div className="card source-card">
      {item ? <>
        <div className="card-heading split">
          <h2>{item.evidence_id.startsWith("ev-contract-") ? `Policy extract · ${clauseId(item)}` : item.evidence_id}</h2>
          <select aria-label="Select evidence source" value={item.evidence_id}
            onChange={(event) => {
              const evidence = items.find((entry) => entry.evidence_id === event.target.value)
              if (evidence) onSelect(evidence)
            }}>
            {items.map((entry) => <option key={entry.evidence_id}>{entry.evidence_id}</option>)}
          </select>
        </div>
        <p className="source-ref mono">{item.source_ref}</p>
        <div className="source-body">
          <div className="source-paper">
            <h3>{item.claim}</h3>
            {file
              ? <AttachmentPreview key={`${run?.id}:${path}:${anchor ?? ""}`} file={file} type={type} anchor={anchor} />
              : <pre className="source-value">{json(item.attributes.value)}</pre>}
          </div>
          <details className="attributes"><summary>Extracted attributes</summary><pre>{JSON.stringify(item.attributes, null, 2)}</pre></details>
        </div>
      </> : <div className="source-body muted">{run ? `No ${tab.toLowerCase()} evidence returned for this claim.` : "Select a claim to inspect its evidence."}</div>}
    </div>
    <div className="card source-note">
      <strong className="row"><Info className="ui-icon" aria-hidden="true" /> Evidence sources</strong>
      <p className="muted">Open an evidence ID to inspect its source reference and extracted value. Uploaded files are available in this tab.</p>
    </div>
  </aside>
}

export default function Review({
  run, move, hasPrevious, hasNext, onAdd, onDegrade, busy, onSample, onScannedSample, onNew,
}: {
  run?: Run; move: (direction: number) => void; hasPrevious: boolean; hasNext: boolean
  onAdd: () => void; onDegrade: () => void; busy: boolean; onSample: () => void; onScannedSample: () => void; onNew: () => void
}) {
  const [selectedId, setSelectedId] = useState<string>()
  const [tab, setTab] = useState<SourceTab>("Source")
  const result = run?.result
  const decision = result?.decision
  const evidence = result?.evidence_store.evidences ?? []
  const selected = evidence.find((item) => item.evidence_id === selectedId)
    ?? evidence.find((item) => item.evidence_id === "ev-contract-c-05" && decision?.citations.includes("C-05"))
  const pick = (item: Evidence) => { setSelectedId(item.evidence_id); setTab(sourceTab(item)) }
  const citation = (id: string) => evidence.find((item) => item.evidence_id === (id.startsWith("C-") ? `ev-contract-${id.toLowerCase()}` : id))
  const evidenceRows = evidence.filter((item) => item.source_type !== "contract")
  const clauses = decision?.citations.filter((id) => id.startsWith("C-")).map(citation).filter((item) => item !== undefined) ?? []

  return <>
    <main className="review">
      {run && result && decision ? <>
        <div className="card claim-toolbar split">
          <h1 className="mono">{decision.claim_id}</h1>
          <div className="row">
            <button className="icon" aria-label="Previous claim" disabled={!hasPrevious} onClick={() => move(-1)}><ChevronLeft className="ui-icon" aria-hidden="true" /></button>
            <button className="icon" aria-label="Next claim" disabled={!hasNext} onClick={() => move(1)}><ChevronRight className="ui-icon" aria-hidden="true" /></button>
          </div>
        </div>

        <section className="card decision">
          <div className="decision-strip">
            <DecisionBadge value={decision.decision} />
            <div><small>Route</small><strong>{routeLabels[decision.route]}</strong></div>
            <div><small>Confidence</small><strong className="mono">{score(decision.confidence)}</strong></div>
            <div><small>Payout</small><strong className="mono">{payout(decision.eligible_amount_eur)}</strong></div>
          </div>
          <p className="explanation">{result.letter.text}</p>
          <div className="row citations" aria-label="Decision citations">
            {decision.citations.map((id) => <button className="ref" key={id}
              onClick={() => { const item = citation(id); if (item) pick(item) }}>{id}</button>)}
          </div>
        </section>

        <section className="card pipeline">
          <details open={result.stages.some((stage) => stage.status !== "ok")}>
            <summary><strong>Pipeline stages</strong><span className="muted">Arbiter input · EvidenceStore only</span></summary>
            <div className="stage-list">
              {result.stages.map((stage) => <div key={stage.stage} className="stage">
                <div className="split">
                  <strong>{stageLabels[stage.stage] ?? readable(stage.stage)}</strong>
                  <span className={`badge ${stage.status === "ok" ? "covered" : "undetermined"}`}>
                    {stage.status} · {stage.attempts} {stage.attempts === 1 ? "attempt" : "attempts"}
                  </span>
                </div>
                {stage.detail && <p>{stage.code} · {stage.detail}</p>}
                {stage.issues?.map((issue, index) => <p key={index}>{issue.code} · {issue.path ?? issue.detail}</p>)}
              </div>)}
            </div>
          </details>
          {!result.stages.some((stage) => stage.status !== "ok") &&
            <p className="stage-line">{result.stages.map((stage) => <span key={stage.stage} className="stage-ok"><Check className="ui-icon" aria-hidden="true" /> {stageLabels[stage.stage] ?? stage.stage}</span>)}</p>}
        </section>

        <div className="review-grid evidence-grid">
          <section className="card">
            <div className="card-heading split"><h2>Evidence ({evidenceRows.length})</h2>
              <button className="button compact" onClick={onAdd}><Plus className="ui-icon" aria-hidden="true" /> Add evidence</button></div>
            <div className="evidence-list">
              {evidenceRows.map((item) => {
                const Icon = sourceIcons[sourceTab(item)]
                return <div key={item.evidence_id} className={`evidence-row ${selected?.evidence_id === item.evidence_id ? "selected" : ""}`}>
                  <span className="evidence-icon"><Icon className="ui-icon" aria-hidden="true" /></span>
                  <div><strong className="mono">{item.evidence_id}</strong><p>{item.claim}</p>
                    {typeof item.attributes.ocr_backend === "string" && <small>OCR · {item.attributes.ocr_backend}</small>}</div>
                  <div className="evidence-actions"><span className="mono">{score(item.confidence)}</span>
                    <button className="text-button" onClick={() => pick(item)}>View source <ExternalLink className="ui-icon" aria-hidden="true" /><span className="sr-only"> {item.evidence_id}</span></button></div>
                </div>
              })}
            </div>
          </section>
          <section className="card priority">
            <div className="card-heading split"><h2>Review priority</h2><strong className="priority-score mono">{score(decision.fraud_score)}</strong></div>
            <div className="card-body">
              <meter min={0} max={1} value={decision.fraud_score} aria-label="Review priority score" />
              <div className="split mono muted"><span>0.00</span><span>1.00</span></div>
              <h3>Signals</h3>
              {decision.fraud_signals.length
                ? <ul>{decision.fraud_signals.map((signal) => <li key={signal}>{readable(signal)}</li>)}</ul>
                : <p className="muted">No fraud signals returned.</p>}
            </div>
          </section>
        </div>

        <div className="review-grid">
          <section className="card">
            <div className="card-heading"><h2>Contract clauses ({clauses.length})</h2></div>
            <div className="card-body">
              {clauses.length ? clauses.map((item) => <div className="clause" key={item.evidence_id}>
                <button className="ref" onClick={() => pick(item)}>{clauseId(item)}</button><p>{item.claim}</p>
              </div>) : <p className="muted">No clauses cited.</p>}
            </div>
          </section>
          <section className="card">
            <div className="card-heading split"><h2>Consistency</h2>
              <span className={`badge ${result.evidence_store.consistency.status === "consistent" ? "covered" : "undetermined"}`}>{result.evidence_store.consistency.status}</span></div>
            <div className="card-body">
              {result.evidence_store.consistency.issues.length
                ? <ul>{result.evidence_store.consistency.issues.map((issue, index) => <li key={index}>{readable(issue)}</li>)}</ul>
                : <p className="muted">No consistency issues returned.</p>}
              {result.attachment_failures.map((issue, index) =>
                <p className="issue" key={index}>{issue.path && `${issue.path} · `}{issue.code}{issue.detail && ` · ${issue.detail}`}</p>)}
            </div>
          </section>
        </div>

        <div className="card review-controls">
          <section><h2>Reviewer actions</h2>
            <div className="row">
              <button className="button compact" onClick={() => download(`${decision.claim_id}.json`, JSON.stringify(result, null, 2), "application/json")}><Download className="ui-icon" aria-hidden="true" /> Download result</button>
              <button className="button compact" onClick={() => download(`${decision.claim_id}-letter.txt`, result.letter.text, "text/plain")}>Download draft letter</button>
            </div>
          </section>
          <section><h2>Degraded cases</h2>
            <button className="button compact" disabled={busy || !run.bundle.attachments.some((item) => item.role === "repair_quote" && Object.hasOwn(run.files, item.path))}
              onClick={onDegrade}>Remove repair estimate and rerun</button>
          </section>
        </div>

        <details className="card draft" open>
          <summary className="card-heading"><strong>Draft customer letter</strong></summary>
          <div className="card-body"><p><strong>{decisionLabels[decision.decision]}{decision.eligible_amount_eur !== null && ` · Payout ${payout(decision.eligible_amount_eur)}`}</strong></p>
            <p>{result.letter.text}</p></div>
        </details>
      </> : <section className="card empty">
        <h1>Review a claim</h1>
        <p className="muted">Enter the incident and policy details, then attach the garage repair estimate if you have it.</p>
        <div className="row">
          <button className="button primary" disabled={busy} onClick={onNew}><Plus className="ui-icon" aria-hidden="true" /> New claim</button>
          <button className="button" disabled={busy} onClick={onSample}><Play className="ui-icon" aria-hidden="true" /> Run sample claim</button>
          <button className="button" disabled={busy} onClick={onScannedSample}><ScanText className="ui-icon" aria-hidden="true" /> Run scanned PDF sample</button>
        </div>
      </section>}
    </main>
    <Sources run={run} selected={selected} onSelect={pick} tab={tab} setTab={setTab} />
  </>
}
