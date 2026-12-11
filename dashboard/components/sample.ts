import { readBundle } from "./claims"

export async function sampleClaim() {
  const path = "shop/quote.txt"
  const quote = new File(["Total TTC: 950 EUR\nEstimate date: 2025-07-18\n"], "quote.txt", { type: "text/plain" })
  const hash = "55082bc9f5639456afc50e20920d4f63d9c1d6f6723559ab1b39cd896f56bbeb"
  const data = {
    claim: { claim_id: "CLM-SYN-001", incident: { date: "2025-07-17", type: "collision" } },
    policy: {
      policy_id: "DEMO-AUTO", effective_from: "2025-01-01", effective_to: "2025-12-31",
      coverage: ["collision_damage"], deductible_eur: "150",
    },
    manifest: {
      claim_id: "CLM-SYN-001",
      attachments: [{ path, role: "repair_quote", type: "text", size_bytes: quote.size, sha256: hash }],
    },
  }
  const file = new File([JSON.stringify(data, null, 2)], "sample-claim.json", { type: "application/json" })
  return { bundle: await readBundle(file), files: { [path]: quote } }
}
