export function resolveApiBase() {
  const envBase = import.meta.env.VITE_API_BASE_URL;
  const raw =
    envBase !== undefined
      ? envBase
      : import.meta.env.PROD
      ? ''
      : 'http://localhost:8000';
  return String(raw).replace(/\/+$/, '');
}

export const API_BASE = resolveApiBase();
const DEFAULT_TIMEOUT_MS = 120_000;

export class ApiError extends Error {
  constructor(message, status, data = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

async function request(path, options = {}, timeoutMs = DEFAULT_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...options,
      signal: controller.signal,
    });
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = { detail: text };
    }

    // HTTP 202 (PENDING_UNKNOWN) is returned as a valid write outcome object
    if (res.status === 202) {
      return { httpStatus: 202, data };
    }

    if (!res.ok) {
      const detail =
        (data && (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))) ||
        `HTTP ${res.status}`;
      throw new ApiError(detail, res.status, data);
    }

    return { httpStatus: res.status, data };
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new ApiError(`Request timed out after ${Math.round(timeoutMs / 1000)}s.`, 408);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function getHealth() {
  const { data } = await request('/health', {}, 10_000);
  return data;
}

export async function getBlockchainStatus() {
  const { data } = await request('/api/blockchain/status', {}, 15_000);
  return data;
}

export async function getDashboardStats() {
  const { data } = await request('/api/dashboard/stats', {}, 15_000);
  return data;
}

export async function getTransactions(limit = 20) {
  const { data } = await request(`/api/transactions?limit=${limit}`, {}, 15_000);
  return data;
}

export async function getRegistryInvoices() {
  const { data } = await request('/api/registry/invoices', {}, 15_000);
  return data;
}

export async function listDocuments() {
  const { data } = await request('/api/documents', {}, 15_000);
  return data;
}

export async function getDocument(documentId) {
  const { data } = await request(`/api/documents/${documentId}`, {}, 15_000);
  return data;
}

export async function uploadDocument(file, uploadedBy = 'SUPPLIER') {
  const form = new FormData();
  form.append('file', file);
  form.append('uploaded_by', uploadedBy);
  const { data } = await request('/api/documents/upload', {
    method: 'POST',
    body: form,
  });
  return data;
}

export async function analyzeDocument(documentId, checkChain = true) {
  const { data } = await request(
    `/api/documents/${documentId}/analyze?check_chain=${checkChain ? 'true' : 'false'}`,
    { method: 'POST' },
  );
  return data;
}

export async function getDocumentAnalysis(documentId) {
  const { data } = await request(`/api/documents/${documentId}/analysis`, {}, 15_000);
  return data;
}

export async function getOnChainInvoice(invoiceKey) {
  const { data } = await request(`/api/invoices/${encodeURIComponent(invoiceKey)}`, {}, 20_000);
  return data;
}

export async function getOnChainCapacity(invoiceKey) {
  const { data } = await request(`/api/invoices/${encodeURIComponent(invoiceKey)}/capacity`, {}, 20_000);
  return data;
}

export async function getOnChainHistory(invoiceKey) {
  const { data } = await request(`/api/invoices/${encodeURIComponent(invoiceKey)}/history`, {}, 20_000);
  return data;
}

export async function registerInvoice(invoiceKey, payload) {
  return request(`/api/invoices/${encodeURIComponent(invoiceKey)}/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function requestFinancing(invoiceKey, payload) {
  return request(`/api/invoices/${encodeURIComponent(invoiceKey)}/request`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function approveFinancing(invoiceKey, payload) {
  return request(`/api/invoices/${encodeURIComponent(invoiceKey)}/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function rejectFinancing(invoiceKey, payload) {
  return request(`/api/invoices/${encodeURIComponent(invoiceKey)}/reject`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function flagDuplicate(invoiceKey, payload) {
  return request(`/api/invoices/${encodeURIComponent(invoiceKey)}/duplicate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}
