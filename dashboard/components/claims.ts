export type Decision = {
  claim_id: string
  decision: "covered" | "undetermined" | "not_covered"
  route: "automatic" | "human_review" | "fraud_review"
  fraud_score: number
  fraud_signals: string[]
  eligible_amount_eur: string | null
  citations: string[]
  confidence: number
  needs_human_review: boolean
  explanation: string
}

export type Evidence = {
  evidence_id: string
  source_type: string
  source_ref: string
  claim: string
  confidence: number
  attributes: Record<string, unknown>
}

export type Stage = {
  stage: string
  status: string
  attempts: number
  code?: string
  detail?: string
  issues?: Issue[]
}

type Issue = { path?: string; stage?: string; code: string; detail?: string }
export type Attachment = { path: string; role: string; type: string }
export type Bundle = { file: File; attachments: Attachment[]; description: string }

export type ClaimResult = {
  decision: Decision
  evidence_store: {
    evidences: Evidence[]
    consistency: { status: string; issues: string[] }
  }
  letter: { kind: string; text: string; deductible_eur?: string }
  stages: Stage[]
  input_issues: string[]
  attachment_failures: Issue[]
}

export type Failure = { text: string; stages: Stage[] }
export type ClaimDraft = { bundle: Bundle; files: Record<string, File> }
export type Run = ClaimDraft & { id: number; result: ClaimResult }

export const maxAttachmentBytes = 20 * 1024 * 1024

type ClaimInput = {
  claim_id: string
  incident: { date: string; type: string; description?: string }
  estimated_amount_eur?: string
}
type PolicyInput = {
  policy_id: string
  effective_from: string
  effective_to: string
  coverage: string[]
  deductible_eur: string
}

export const routeLabels = { automatic: "Automatic", human_review: "Review", fraud_review: "Fraud Review" }
export const decisionLabels = { covered: "Covered", undetermined: "Undetermined", not_covered: "Not covered" }
export const stageLabels: Record<string, string> = {
  intake: "Input validation",
  form: "Agent formulaire",
  repair_quote: "Agent PDF",
  damage_image: "Agent image",
  audit: "Cohérence et fraude",
  policy_retrieval: "Raisonneur contrat",
  arbiter: "Arbitre aveugle",
  release: "Valider les citations",
}

export const readable = (value: string) => value.replaceAll("_", " ")
export const score = (value: number) => value.toFixed(2)
export const payout = (value: string | null) => value === null ? "—" : `EUR ${Number(value).toLocaleString("en-GB", { minimumFractionDigits: 2 })}`

export async function readBundle(file: File): Promise<Bundle> {
  if (file.size > 1024 * 1024) throw new Error("The JSON bundle exceeds 1 MiB.")
  const data = JSON.parse(await file.text())
  if (!data?.claim || !Array.isArray(data?.manifest?.attachments)) {
    throw new Error("Choose a bundle containing a claim and an attachment manifest.")
  }
  const attachments = data.manifest.attachments as Attachment[]
  if (attachments.some((item) => typeof item?.path !== "string" || !item.path) ||
      new Set(attachments.map((item) => item.path)).size !== attachments.length) {
    throw new Error("Each attachment must have a unique path in the manifest.")
  }
  if (attachments.length > 16) throw new Error("The manifest exceeds 16 attachments.")
  const incident = data.claim.incident
  return {
    file, attachments,
    description: [incident?.type, incident?.date].filter((value): value is string => typeof value === "string")
      .map(readable).join(" · "),
  }
}

export async function createClaimDraft(
  claim: ClaimInput, policy: PolicyInput, quote?: File,
): Promise<ClaimDraft> {
  if (!claim.claim_id || !policy.policy_id) throw new Error("Enter a claim reference and policy number.")
  if (policy.effective_from > policy.effective_to) throw new Error("Policy end date must be on or after its start date.")

  const attachments = []
  const files: Record<string, File> = {}
  if (quote) {
    const extension = quote.name.split(".").at(-1)?.toLowerCase()
    if (extension !== "pdf" && extension !== "txt") throw new Error("Attach a PDF or text repair estimate.")
    if (!quote.size || quote.size > maxAttachmentBytes) throw new Error("The repair estimate must be between 1 byte and 20 MiB.")
    if (!globalThis.crypto?.subtle) throw new Error("Open the dashboard using localhost or HTTPS to attach a repair estimate.")

    const path = `shop/quote.${extension}`
    const digest = await crypto.subtle.digest("SHA-256", await quote.arrayBuffer())
    const sha256 = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("")
    attachments.push({ path, type: extension === "pdf" ? "pdf" : "text", role: "repair_quote", size_bytes: quote.size, sha256 })
    files[path] = quote
  }

  const data = { claim, policy, manifest: { claim_id: claim.claim_id, attachments } }
  const bundle = await readBundle(new File([JSON.stringify(data)], "claim.json", { type: "application/json" }))
  return { bundle, files }
}

export function download(name: string, data: string, type: string) {
  const url = URL.createObjectURL(new Blob([data], { type }))
  const link = document.createElement("a")
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
