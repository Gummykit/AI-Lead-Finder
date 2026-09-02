// Ported verbatim from the approved design's renderVals() threshold logic
// (Results.dc.html / Pipeline.dc.html / LeadDetail.dc.html).

export function scoreColor(score: number | null): string {
  if (score === null) return "var(--text-faint)";
  if (score >= 90) return "var(--good)";
  if (score >= 80) return "var(--accent)";
  if (score >= 65) return "var(--warn)";
  return "var(--text-faint)";
}

export function scoreSoftColor(score: number | null): string {
  if (score === null) return "var(--surface-sunken)";
  if (score >= 90) return "var(--good-soft)";
  if (score >= 80) return "var(--accent-soft)";
  return "var(--warn-soft)";
}

export function actionFor(score: number | null): string {
  if (score === null) return "Monitor";
  if (score >= 80) return "Contact";
  if (score >= 65) return "Research";
  return "Monitor";
}

export function priorityLabel(score: number | null): string {
  if (score === null) return "Unscored";
  if (score >= 90) return "High Priority";
  if (score >= 80) return "Strong Opportunity";
  if (score >= 65) return "Worth Investigating";
  return "Low Priority";
}
