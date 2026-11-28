/**
 * Shared parsing & status-mapping helpers used by both the React UI and smoke tests.
 */

export const HISTORY_STATUS_MAP = {
  0: 'PENDING',
  1: 'APPROVED',
  2: 'REJECTED_BY_CONTRACT',
  3: 'REJECTED_BY_BANK',
};

export const REJECT_REASON_MAP = {
  0: 'NONE',
  1: 'LIMIT_EXCEEDED',
  2: 'INVOICE_FULLY_FINANCED',
};

export function mapHistoryStatus(status) {
  if (typeof status === 'number' && status in HISTORY_STATUS_MAP) {
    return HISTORY_STATUS_MAP[status];
  }
  return String(status ?? '');
}

export function mapRejectReason(reason) {
  if (typeof reason === 'number' && reason in REJECT_REASON_MAP) {
    return REJECT_REASON_MAP[reason];
  }
  return String(reason ?? 'NONE');
}

export function parseAnalysisRecord(record) {
  if (!record || record.result_json == null) return null;
  return typeof record.result_json === 'string'
    ? JSON.parse(record.result_json)
    : record.result_json;
}
