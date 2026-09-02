function Star({ fill }: { fill: number }) {
  // fill: 0 (empty) to 1 (full). Renders a clipped filled star over an
  // outlined star for accurate partial-star display (e.g. 4.3/5).
  const id = `star-clip-${Math.round(fill * 100)}`;
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" style={{ flexShrink: 0 }}>
      <defs>
        <clipPath id={id}>
          <rect x="0" y="0" width={24 * fill} height="24" />
        </clipPath>
      </defs>
      <path
        d="M12 2.5l2.9 6.1 6.6.7-4.9 4.6 1.3 6.6-5.9-3.3-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.7z"
        fill="none"
        stroke="var(--border-strong)"
        strokeWidth="1.3"
        strokeLinejoin="round"
      />
      <path
        d="M12 2.5l2.9 6.1 6.6.7-4.9 4.6 1.3 6.6-5.9-3.3-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.7z"
        fill="var(--warn)"
        clipPath={`url(#${id})`}
      />
    </svg>
  );
}

/**
 * A 0-5 star display for a real Google Places rating. Not the same as
 * the AI opportunity score (0-100) shown elsewhere -- this is the
 * business's actual public customer rating, only present for
 * live-sourced vendor/organization leads.
 */
export function StarRating({
  rating,
  count,
  size = "sm",
}: {
  rating: number | null;
  count?: number | null;
  size?: "sm" | "md";
}) {
  if (rating == null) return null;

  const stars = [0, 1, 2, 3, 4].map((i) => Math.max(0, Math.min(1, rating - i)));
  const fontSize = size === "md" ? 13 : 11.5;

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 4 }} title={`${rating.toFixed(1)} out of 5`}>
      <div style={{ display: "flex", gap: 1 }}>
        {stars.map((fill, i) => (
          <Star key={i} fill={fill} />
        ))}
      </div>
      <span className="mono" style={{ fontSize, fontWeight: 600, color: "var(--text-soft)" }}>
        {rating.toFixed(1)}
      </span>
      {count != null && (
        <span style={{ fontSize: fontSize - 1, color: "var(--text-faint)" }}>({count.toLocaleString()})</span>
      )}
    </div>
  );
}
