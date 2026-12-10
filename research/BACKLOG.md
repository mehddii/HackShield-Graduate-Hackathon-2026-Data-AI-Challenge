# Development hypotheses

1. **Grouped or comma-decimal EUR totals.** A synthetic French quote has a thousands separator and comma decimals. A strict normalization step may recover the amount and prevent one review. Verify malformed grouping and keep conflicting totals ambiguous.
2. **Quote revisions.** When quotes give different totals, prefer an explicit, well-supported current revision. Revisions require independently labeled development examples before tuning.
3. **Net, tax and gross checks.** Preserve gross as the payout input. Add a hold for conflicting declared totals only after measuring it on labels for this specific failure.
4. **Vision track.** Establish the frozen real-image split and coverage of panel labels before evaluating RF-DETR or a vision-language model.
