export function EligibilityBadge({ status }) {
  if (!status) return null;
  const styles = {
    ELIGIBLE: "bg-emerald-50 text-emerald-700 border-emerald-200",
    POTENTIALLY_ELIGIBLE: "bg-amber-50 text-amber-700 border-amber-200",
    NOT_ELIGIBLE: "bg-rose-50 text-rose-700 border-rose-200",
  };
  const labels = {
    ELIGIBLE: "Eligible",
    POTENTIALLY_ELIGIBLE: "Potentially Eligible",
    NOT_ELIGIBLE: "Not Eligible",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${styles[status] || "bg-slate-100 text-slate-700 border-slate-200"}`}>
      {labels[status] || status}
    </span>
  );
}

export function ProvenanceBadge({ status }) {
  const styles = {
    LIVE_OFFICIAL: "bg-blue-50 text-blue-700 border-blue-200",
    VERIFIED_IMPORT: "bg-emerald-50 text-emerald-700 border-emerald-200",
    PENDING_REVIEW: "bg-amber-50 text-amber-700 border-amber-200",
    TEST_FIXTURE: "bg-purple-50 text-purple-700 border-purple-200",
    REJECTED: "bg-rose-50 text-rose-700 border-rose-200",
  };
  const labels = {
    LIVE_OFFICIAL: "Live Official",
    VERIFIED_IMPORT: "Verified Import",
    PENDING_REVIEW: "Pending Review",
    TEST_FIXTURE: "Test Fixture",
    REJECTED: "Rejected",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${styles[status] || "bg-slate-100 text-slate-600 border-slate-200"}`}>
      {labels[status] || status}
    </span>
  );
}

export function EmailStatusBadge({ status }) {
  const styles = {
    SENT: "bg-emerald-50 text-emerald-700 border-emerald-200",
    DRY_RUN: "bg-amber-50 text-amber-700 border-amber-200",
    FAILED: "bg-rose-50 text-rose-700 border-rose-200",
    SKIPPED_UNSUBSCRIBED: "bg-slate-100 text-slate-600 border-slate-200",
    SKIPPED_UNVERIFIED: "bg-slate-100 text-slate-600 border-slate-200",
  };
  const labels = {
    SENT: "Delivered",
    DRY_RUN: "Dry Run (Not Sent)",
    FAILED: "Failed",
    SKIPPED_UNSUBSCRIBED: "Unsubscribed",
    SKIPPED_UNVERIFIED: "Unverified Email",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${styles[status] || "bg-slate-100 text-slate-600 border-slate-200"}`}>
      {labels[status] || status}
    </span>
  );
}
