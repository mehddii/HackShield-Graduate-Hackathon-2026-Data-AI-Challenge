"use client"

import { Check, Info, Upload } from "lucide-react"
import { useRef, useState } from "react"
import { payout, readable } from "./claims"

type Data = Record<string, unknown>
type Report = { name: string; data: Data; stress: boolean }
type View = "Overview" | "Cases" | "Perturbations"
type Metric = [label: string, value: string, detail?: string]

const record = (value: unknown): Data =>
  value && typeof value === "object" && !Array.isArray(value) ? value as Data : {}
const num = (value: unknown) => typeof value === "number" && Number.isFinite(value) ? value : undefined
const label = (value: unknown) => typeof value === "string" ? readable(value) : "—"
const pct = (value: unknown) => num(value) === undefined ? "—" : `${(Number(value) * 100).toLocaleString("en-GB", { maximumFractionDigits: 2 })}%`
const count = (value: unknown) => num(value)?.toLocaleString("en-GB") ?? "—"
const ratio = (a: unknown, b: unknown) => num(a) !== undefined && num(b) && Number(b) > 0 ? Number(a) / Number(b) : undefined
const fraction = (a: unknown, b: unknown) => num(a) !== undefined && num(b) !== undefined ? `${a} / ${b}` : undefined
const ms = (value: unknown) => num(value) === undefined ? "—" : `${Math.round(Number(value))} ms`
const names: Record<string, string> = {
  official_contract: "Official contract", evidence_schema: "Evidence schema", citation_gate: "Citation validation",
  blind_arbiter: "Blind arbiter", replay: "Deterministic replay", letter_consistency: "Letter consistency",
  fake_citation_rejected: "Reject fake citation",
  blind_with_uploads_and_source_refs_removed: "Blind with uploads and source references removed",
}

export default function Evaluation() {
  const [report, setReport] = useState<Report>()
  const [error, setError] = useState("")
  const [view, setView] = useState<View>("Overview")
  const readId = useRef(0)
  const data = report?.data ?? {}
  const counts = record(data.counts)
  const latency = record(data.latency_ms)
  const fraud = record(data.fraud_review)
  const matrix = record(fraud.confusion)
  const cases = Array.isArray(data.private_rows) ? data.private_rows.map(record) : []
  const checks = Object.entries({ ...record(data.gates), ...record(data.controls) })
    .filter((entry): entry is [string, boolean] => typeof entry[1] === "boolean")
  const perturbations = cases.filter((item) => item.group === "perturbation")
  const overview: Metric[] = report?.stress ? [
    ["Decision accuracy", pct(data.decision_accuracy), fraction(counts.decisions, counts.cases)],
    ["Exact decision, route & payout", pct(data.joint_accuracy), fraction(counts.exact, counts.cases)],
    ["Human-review rate", pct(ratio(counts.reviews, counts.cases)), fraction(counts.reviews, counts.cases)],
    ["Invalid citation rate", pct(ratio(counts.invalid_citation_references, counts.citation_references)),
      fraction(counts.invalid_citation_references, counts.citation_references)],
    ["Mean latency", ms(latency.mean)], ["P95 latency", ms(latency.p95)],
    ["Cost per claim", "—", "Report does not measure cost"],
  ] : [
    ["Exact decision, route & payout", pct(ratio(data.exact_decision_route_amount, data.dev_case_count)),
      fraction(data.exact_decision_route_amount, data.dev_case_count)],
    ["Material facts correct", pct(ratio(data.material_facts_correct, data.material_facts_total)),
      fraction(data.material_facts_correct, data.material_facts_total)],
    ["Wrong automatic outcomes", count(data.wrong_auto)], ["Unnecessary reviews", count(data.unnecessary_review)],
    ["Release gates passed", checks.length ? count(checks.filter(([, ok]) => ok).length) : "—",
      checks.length ? `of ${checks.length}` : undefined],
  ]

  async function importReport(file?: File) {
    if (!file) return
    const id = ++readId.current
    setError("")
    try {
      if (file.size > 5 * 1024 * 1024) throw new Error("The report exceeds 5 MiB.")
      const data = record(JSON.parse(await file.text()))
      const stress = num(record(data.counts).cases) !== undefined
      if (!stress && num(data.dev_case_count) === undefined) {
        throw new Error("Choose the JSON report from evaluate.py or run_stress.py.")
      }
      if (id === readId.current) { setReport({ name: file.name, data, stress }); setView("Overview") }
    } catch (error) {
      if (id === readId.current) setError(error instanceof SyntaxError ? "The report must be valid JSON." : (error as Error).message)
    }
  }

  function table(rows: Data[]) {
    return <div className="table-scroll"><table>
      <thead><tr><th>Case</th><th>Expected route</th><th>Actual route</th><th>Decision</th><th>Payout</th><th>Issues</th><th>Result</th></tr></thead>
      <tbody>{rows.map((row, index) => <tr key={index}>
        <th scope="row" className="mono">{label(row.id)}</th><td>{label(row.expected_route)}</td>
        <td>{label(row.actual_route)}</td><td>{label(row.actual_decision)}</td>
        <td className="mono">{typeof row.actual_amount === "string" ? payout(row.actual_amount) : "—"}</td>
        <td>{Array.isArray(row.issues) ? row.issues.map(label).join(", ") || "—" : "—"}</td>
        <td><span className={`badge ${row.exact === true ? "covered" : "not_covered"}`}>{row.exact === true ? "Pass" : "Fail"}</span></td>
      </tr>)}</tbody>
    </table></div>
  }

  return <main className="evaluation">
    <div className="split evaluation-heading">
      <div><h1>Evaluation</h1>{report && <p className="mono muted">{report.stress ? "Stress report" : "Evaluator report"} · {report.name}</p>}</div>
      <label className="button primary report-picker"><Upload className="ui-icon" aria-hidden="true" /> Import report
        <input aria-label="Import evaluation report" type="file" accept=".json,application/json"
          onChange={(event) => { void importReport(event.target.files?.[0]); event.target.value = "" }} />
      </label>
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {report ? <>
      <nav className="segmented evaluation-tabs" aria-label="Evaluation views">
        {(["Overview", "Cases", "Perturbations"] as const).map((name) =>
          <button key={name} aria-pressed={name === view} onClick={() => setView(name)}>{name}</button>)}
      </nav>
      {view === "Overview" && <>
        <div className="metrics">{overview.map(([title, value, detail]) => <section className="card metric" key={title}>
          <h2>{title}</h2><strong className="mono">{value}</strong>{detail && <p className="muted">{detail}</p>}
        </section>)}</div>
        {report.stress && Object.keys(matrix).length > 0 && <div className="evaluation-grid">
          <section className="card card-body"><h2>Fraud-review metrics</h2>
            <dl className="fraud-metrics">{[["Precision", fraud.precision], ["Recall", fraud.recall], ["F1", fraud.f1], ["False positives", matrix.fp]]
              .map(([title, value], index) => <div key={String(title)}><dt>{String(title)}</dt><dd>{index === 3 ? count(value) : pct(value)}</dd></div>)}</dl>
          </section>
          <section className="card card-body"><h2>Confusion matrix</h2>
            <table><thead><tr><th></th><th>Predicted fraud review</th><th>Predicted other</th></tr></thead>
              <tbody><tr><th scope="row">Actual fraud review</th><td>{count(matrix.tp)}</td><td>{count(matrix.fn)}</td></tr>
                <tr><th scope="row">Actual other</th><td>{count(matrix.fp)}</td><td>{count(matrix.tn)}</td></tr></tbody>
            </table>
          </section>
        </div>}
      </>}
      {view === "Cases" && <section className="card">
        <div className="card-heading"><h2>Evaluation cases</h2></div>
        {cases.length ? table(cases) : <p className="card-body muted">This report contains aggregate results only.</p>}
      </section>}
      {view === "Perturbations" && <section className="card">
        <div className="card-heading"><h2>Perturbation tests</h2></div>
        {perturbations.length ? table(perturbations) : <p className="card-body muted">This report contains no individual perturbation results.</p>}
      </section>}
      {view !== "Cases" && checks.length > 0 && <section className="card">
        <div className="card-heading"><h2>{report.stress ? "Controls" : "Release gates"}</h2></div>
        <ul className="checks">{checks.map(([key, ok]) =>
          <li className="split" key={key}><span>{names[key] ?? readable(key)}</span><span className={`badge ${ok ? "covered" : "not_covered"}`}>{ok ? <><Check className="ui-icon" aria-hidden="true" /> Pass</> : "Fail"}</span></li>)}</ul>
      </section>}
      <p className="evaluation-note"><Info className="ui-icon" aria-hidden="true" /> Metrics are read from the imported report.</p>
    </> : <section className="card empty">
      <h2>Open an evaluation report</h2>
      <p className="muted">Import the JSON output from the development evaluator or the stress runner.</p>
    </section>}
  </main>
}
