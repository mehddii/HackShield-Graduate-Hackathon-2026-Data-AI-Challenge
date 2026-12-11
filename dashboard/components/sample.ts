import { createClaimDraft } from "./claims"

const policy = {
  policy_id: "DEMO-AUTO", effective_from: "2025-01-01", effective_to: "2025-12-31",
  coverage: ["collision_damage"], deductible_eur: "150",
}

export function sampleClaim() {
  const claim = { claim_id: "CLM-SYN-001", incident: { date: "2025-07-17", type: "collision" } }
  const quote = new File(["Total TTC: 950 EUR\nEstimate date: 2025-07-18\n"], "quote.txt", { type: "text/plain" })
  return createClaimDraft(claim, policy, quote)
}

export async function scannedSampleClaim(signal: AbortSignal) {
  const response = await fetch("/samples/scanned-repair-quote.pdf", { signal })
  if (!response.ok) throw new Error("Could not load the scanned sample PDF.")
  const quote = new File([await response.blob()], "scanned-repair-quote.pdf", { type: "application/pdf" })
  const claim = {
    claim_id: "CLM-SYN-PDF",
    incident: { date: "2025-07-17", type: "collision", description: "Front bumper dented." },
    estimated_amount_eur: "960.00",
  }
  return createClaimDraft(claim, { ...policy, deductible_eur: "125" }, quote)
}
