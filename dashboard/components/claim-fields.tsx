import { createClaimDraft } from "./claims"

export function prepareNewClaim(data: FormData) {
  const field = (name: string) => String(data.get(name) ?? "").trim()
  const quote = data.get("quote")
  return createClaimDraft({
    claim_id: field("claim_id"),
    incident: { date: field("incident_date"), type: field("incident_type"), description: field("description") },
    estimated_amount_eur: field("estimate") || undefined,
  }, {
    policy_id: field("policy_id"),
    effective_from: field("effective_from"),
    effective_to: field("effective_to"),
    coverage: field("coverage") === "collision" ? ["collision_damage"] : [],
    deductible_eur: field("deductible_eur"),
  }, quote instanceof File && quote.name ? quote : undefined)
}

export default function ClaimFields({ busy }: { busy: boolean }) {
  return <>
    <fieldset disabled={busy}>
      <legend>Incident</legend>
      <div className="claim-fields">
        <label className="field">Claim reference<input name="claim_id" maxLength={80} required /></label>
        <label className="field">Incident date<input type="date" name="incident_date" required /></label>
        <label className="field">Incident type
          <select name="incident_type" defaultValue="" required>
            <option value="" disabled>Select a type</option>
            <option value="collision">Collision</option>
            <option value="mechanical_failure">Mechanical failure</option>
            <option value="other">Other</option>
          </select>
        </label>
        <label className="field">Declared estimate (€), optional
          <input name="estimate" type="number" min="0" max="1000000000000" step="0.01" />
        </label>
      </div>
      <label className="field">What happened? (optional)<textarea name="description" rows={2} maxLength={4000} /></label>
    </fieldset>
    <fieldset disabled={busy}>
      <legend>Policy</legend>
      <div className="claim-fields">
        <label className="field">Policy number<input name="policy_id" maxLength={80} required /></label>
        <label className="field">Collision coverage
          <select name="coverage" defaultValue="" required>
            <option value="" disabled>Select coverage</option>
            <option value="collision">Included</option>
            <option value="excluded">Excluded</option>
          </select>
        </label>
        <label className="field">Policy start date<input type="date" name="effective_from" required /></label>
        <label className="field">Policy end date<input type="date" name="effective_to" required /></label>
        <label className="field">Deductible (€)
          <input name="deductible_eur" type="number" min="0" max="1000000000000" step="0.01" required />
        </label>
      </div>
    </fieldset>
    <label className="field">
      <strong>Garage repair estimate (optional)</strong>
      <input name="quote" type="file" accept=".pdf,.txt,application/pdf,text/plain" disabled={busy} />
      <small>Attach the garage’s PDF or text estimate, up to 20 MiB.</small>
    </label>
  </>
}
