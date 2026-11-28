const STYLES = {
  LOW: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  MEDIUM: 'bg-amber-100 text-amber-800 border-amber-200',
  HIGH: 'bg-orange-100 text-orange-800 border-orange-200',
  CRITICAL: 'bg-red-100 text-red-800 border-red-200',
  CONFIRMED: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  APPROVED: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  PENDING: 'bg-blue-100 text-blue-800 border-blue-200',
  PENDING_UNKNOWN: 'bg-amber-100 text-amber-800 border-amber-200',
  FAILED: 'bg-red-100 text-red-800 border-red-200',
  REJECTED_BY_CONTRACT: 'bg-red-100 text-red-800 border-red-200',
  REJECTED_BY_BANK: 'bg-rose-100 text-rose-800 border-rose-200',
  EXACT_FILE: 'bg-red-100 text-red-800 border-red-200',
  SAME_FINGERPRINT: 'bg-orange-100 text-orange-800 border-orange-200',
  SIMILAR: 'bg-amber-100 text-amber-800 border-amber-200',
  NONE: 'bg-slate-100 text-slate-700 border-slate-200',
};

export default function StatusBadge({ value }) {
  const key = String(value || 'NONE').toUpperCase();
  const cls = STYLES[key] || 'bg-slate-100 text-slate-700 border-slate-200';
  return (
    <span className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-semibold ${cls}`}>
      {key}
    </span>
  );
}
