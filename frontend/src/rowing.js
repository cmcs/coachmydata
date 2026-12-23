// Rowing measures as the backend sends them on an activity's `rowing` field
// (garmin_router._add_rowing): water rows have a split per 500 m; erg rows from
// an unpaired watch only a stroke rate, since their distance isn't measured.
export function rowingLabel(rowing) {
  if (!rowing) return null;
  const parts = [];
  if (rowing.split) parts.push(`${rowing.split}/500m`);
  if (rowing.spm) parts.push(`${rowing.spm} spm`);
  return parts.length ? parts.join(' · ') : null;
}
