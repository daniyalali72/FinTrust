import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  API_BASE,
  analyzeDocument,
  approveFinancing,
  flagDuplicate,
  getBlockchainStatus,
  getDashboardStats,
  getDocument,
  getDocumentAnalysis,
  getHealth,
  getOnChainCapacity,
  getOnChainHistory,
  getOnChainInvoice,
  getTransactions,
  listDocuments,
  registerInvoice,
  rejectFinancing,
  requestFinancing,
  uploadDocument,
} from './api/client';
import ErrorAlert from './components/ErrorAlert';
import LoadingSpinner from './components/LoadingSpinner';
import StatusBadge from './components/StatusBadge';
import { dollarsToCents, formatCents, similarityToBps } from './utils/money';
import { mapHistoryStatus, mapRejectReason, parseAnalysisRecord } from './utils/parsers';

const ROLES = [
  { label: 'Supplier', value: 'SUPPLIER', bank: null },
  { label: 'Bank A', value: 'BANK_A', bank: 'BANK_A' },
  { label: 'Bank B', value: 'BANK_B', bank: 'BANK_B' },
  { label: 'Admin', value: 'ADMIN', bank: null },
];

function shortHex(val) {
  if (!val || val.length < 16) return val || '—';
  return `${val.slice(0, 10)}…${val.slice(-6)}`;
}

export default function App() {
  // --- Role selector (persisted in localStorage) ---
  const [role, setRole] = useState(() => {
    const saved = localStorage.getItem('fintrust_demo_role');
    return ROLES.some((r) => r.value === saved) ? saved : 'BANK_A';
  });

  const handleRoleChange = (nextRole) => {
    setRole(nextRole);
    localStorage.setItem('fintrust_demo_role', nextRole);
  };

  const activeBank = useMemo(() => {
    const found = ROLES.find((r) => r.value === role);
    return found ? found.bank : null;
  }, [role]);

  // --- Global status & dashboard ---
  const [backendOk, setBackendOk] = useState(null);
  const [chainStatus, setChainStatus] = useState(null);
  const [stats, setStats] = useState(null);
  const [transactions, setTransactions] = useState([]);
  const [documents, setDocuments] = useState([]);

  // --- Selected document & analysis ---
  const [selectedDoc, setSelectedDoc] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [selectedFile, setSelectedFile] = useState(null);

  // --- On-chain status for active key ---
  const [onChainInvoice, setOnChainInvoice] = useState(null);
  const [onChainCapacity, setOnChainCapacity] = useState(null);
  const [onChainHistory, setOnChainHistory] = useState([]);
  const [onChainError, setOnChainError] = useState(null);

  // --- Action inputs & results ---
  const [amountDollars, setAmountDollars] = useState('40000');
  const [requestIdInput, setRequestIdInput] = useState('');
  const [actionResults, setActionResults] = useState([]);

  // --- Busy / error state ---
  const [busyLabel, setBusyLabel] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const isBusy = Boolean(busyLabel);

  // Active key: prefer matched_invoice_key from analysis if present
  const matchedOriginalKey = analysis?.matched_invoice_key || null;
  const activeInvoiceKey = matchedOriginalKey || selectedDoc?.invoice_key || '';
  const usingMatchedKey = Boolean(
    matchedOriginalKey && selectedDoc?.invoice_key && matchedOriginalKey !== selectedDoc.invoice_key
  ) || Boolean(matchedOriginalKey && analysis?.duplicate_type && analysis.duplicate_type !== 'NONE');

  // --- Refresh helpers ---
  const refreshDashboardAndLists = useCallback(async () => {
    try {
      const [s, txs, docs] = await Promise.all([
        getDashboardStats(),
        getTransactions(20),
        listDocuments(),
      ]);
      setStats(s);
      setTransactions(txs);
      setDocuments(docs);
    } catch (err) {
      setErrorMsg(err.message || 'Failed to load dashboard data.');
    }
  }, []);

  const refreshOnChainState = useCallback(async (key) => {
    if (!key) {
      setOnChainInvoice(null);
      setOnChainCapacity(null);
      setOnChainHistory([]);
      setOnChainError(null);
      return;
    }
    setOnChainError(null);
    try {
      const [inv, cap, hist] = await Promise.all([
        getOnChainInvoice(key),
        getOnChainCapacity(key),
        getOnChainHistory(key),
      ]);
      setOnChainInvoice(inv);
      setOnChainCapacity(cap);
      setOnChainHistory(hist || []);
      // Auto-populate requestIdInput with latest PENDING request if present
      const pending = [...(hist || [])].reverse().find((h) => h.status === 0);
      if (pending && pending.requestId) {
        setRequestIdInput(String(pending.requestId));
      }
    } catch (err) {
      setOnChainInvoice(null);
      setOnChainCapacity(null);
      setOnChainHistory([]);
      setOnChainError(err.message || 'Could not read on-chain state.');
    }
  }, []);

  // Poll /health every 15s + initial load
  useEffect(() => {
    let mounted = true;
    const pollHealth = async () => {
      try {
        await getHealth();
        if (mounted) setBackendOk(true);
      } catch {
        if (mounted) setBackendOk(false);
      }
    };
    pollHealth();
    const timer = setInterval(pollHealth, 15_000);

    getBlockchainStatus()
      .then((cs) => mounted && setChainStatus(cs))
      .catch(() => mounted && setChainStatus(null));

    refreshDashboardAndLists();
    return () => {
      mounted = false;
      clearInterval(timer);
    };
  }, [refreshDashboardAndLists]);

  useEffect(() => {
    if (activeInvoiceKey) {
      refreshOnChainState(activeInvoiceKey);
    } else {
      setOnChainInvoice(null);
      setOnChainCapacity(null);
      setOnChainHistory([]);
    }
  }, [activeInvoiceKey, refreshOnChainState]);

  // --- Select existing document ---
  const handleSelectDocument = async (docId) => {
    setErrorMsg('');
    setBusyLabel('Loading document...');
    try {
      const doc = await getDocument(docId);
      setSelectedDoc(doc);
      try {
        const rec = await getDocumentAnalysis(docId);
        setAnalysis(parseAnalysisRecord(rec));
      } catch {
        setAnalysis(null);
      }
    } catch (err) {
      setErrorMsg(err.message || 'Failed to load document.');
    } finally {
      setBusyLabel('');
    }
  };

  // --- Upload PDF ---
  const handleUpload = async (e) => {
    e.preventDefault();
    if (!selectedFile) {
      setErrorMsg('Please choose a PDF file first.');
      return;
    }
    setErrorMsg('');
    setBusyLabel('Uploading & extracting PDF...');
    try {
      const uploadedBy = activeBank || role || 'SUPPLIER';
      const up = await uploadDocument(selectedFile, uploadedBy);
      const doc = await getDocument(up.document_id);
      setSelectedDoc(doc);
      setAnalysis(null);
      setSelectedFile(null);
      await refreshDashboardAndLists();
    } catch (err) {
      setErrorMsg(err.message || 'Upload failed.');
    } finally {
      setBusyLabel('');
    }
  };

  // --- Analyze document ---
  const handleAnalyze = async () => {
    if (!selectedDoc) return;
    setErrorMsg('');
    setBusyLabel('Analyzing document (checking Fuji)...');
    try {
      const res = await analyzeDocument(selectedDoc.document_id, true);
      setAnalysis(res);
      const updated = await getDocument(selectedDoc.document_id);
      setSelectedDoc(updated);
      await refreshDashboardAndLists();
    } catch (err) {
      setErrorMsg(err.message || 'Analysis failed.');
    } finally {
      setBusyLabel('');
    }
  };

  // --- Blockchain write runner ---
  const runWriteAction = async (actionName, fn) => {
    if (!activeBank) {
      setErrorMsg('Select Bank A or Bank B in the demo role selector to sign on-chain transactions.');
      return;
    }
    if (!activeInvoiceKey) {
      setErrorMsg('No invoice_key available for the selected document.');
      return;
    }
    setErrorMsg('');
    setBusyLabel(`waiting for confirmation on Fuji... (${actionName})`);
    try {
      const { httpStatus, data } = await fn();
      const entry = {
        id: Date.now(),
        action: actionName,
        bank: activeBank,
        httpStatus,
        ...data,
      };
      setActionResults((prev) => [entry, ...prev]);

      if (data?.request_id && actionName === 'REQUEST') {
        setRequestIdInput(String(data.request_id));
      }

      await Promise.all([
        refreshDashboardAndLists(),
        refreshOnChainState(activeInvoiceKey),
      ]);
    } catch (err) {
      setErrorMsg(err.message || `${actionName} failed.`);
    } finally {
      setBusyLabel('');
    }
  };

  const handleRegister = () => {
    const cents = selectedDoc?.fields?.total_amount_cents;
    const sha = selectedDoc?.file_sha256;
    if (!cents || !sha) {
      setErrorMsg('Document is missing total_amount_cents or file_sha256.');
      return;
    }
    return runWriteAction('REGISTER', () =>
      registerInvoice(activeInvoiceKey, {
        invoice_key: activeInvoiceKey,
        doc_hash: `0x${sha}`,
        invoice_value: Number(cents),
        advance_rate_bps: 8000,
        bank: activeBank,
      }),
    );
  };

  const handleRequestFinancing = () => {
    let cents;
    try {
      cents = dollarsToCents(amountDollars);
    } catch (err) {
      setErrorMsg(err.message);
      return;
    }
    return runWriteAction('REQUEST', () =>
      requestFinancing(activeInvoiceKey, {
        invoice_key: activeInvoiceKey,
        amount: cents,
        bank: activeBank,
      }),
    );
  };

  const handleApprove = () => {
    const rid = parseInt(requestIdInput, 10);
    if (!rid || rid <= 0) {
      setErrorMsg('Enter a valid positive Request ID to approve.');
      return;
    }
    return runWriteAction('APPROVE', () =>
      approveFinancing(activeInvoiceKey, {
        invoice_key: activeInvoiceKey,
        request_id: rid,
        bank: activeBank,
      }),
    );
  };

  const handleReject = () => {
    const rid = parseInt(requestIdInput, 10);
    if (!rid || rid <= 0) {
      setErrorMsg('Enter a valid positive Request ID to reject.');
      return;
    }
    return runWriteAction('REJECT', () =>
      rejectFinancing(activeInvoiceKey, {
        invoice_key: activeInvoiceKey,
        request_id: rid,
        bank: activeBank,
      }),
    );
  };

  const handleFlagDuplicate = () => {
    const sha = selectedDoc?.file_sha256;
    if (!sha) {
      setErrorMsg('Selected document has no file_sha256.');
      return;
    }
    const sim = analysis?.duplicate_similarity;
    if (sim === null || sim === undefined) {
      setErrorMsg('Run Analyze first so similarity_bps can be computed from the analysis.');
      return;
    }
    const bps = similarityToBps(sim);
    return runWriteAction('FLAG_DUPLICATE', () =>
      flagDuplicate(activeInvoiceKey, {
        invoice_key: activeInvoiceKey,
        new_doc_hash: `0x${sha}`,
        similarity_bps: bps,
        bank: activeBank,
      }),
    );
  };

  const contractExplorerUrl = chainStatus?.contractAddress
    ? `https://testnet.snowscan.xyz/address/${chainStatus.contractAddress}`
    : null;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* 1. Header */}
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-3">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-xl font-bold tracking-tight text-slate-900">FinTrust</h1>
            <span className="rounded bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900 border border-amber-300">
              SYNTHETIC DEMO DATA - Avalanche Fuji Testnet
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-4 text-xs">
            <div className="flex items-center gap-1.5">
              <span
                className={`inline-block h-2.5 w-2.5 rounded-full ${
                  backendOk === true
                    ? 'bg-emerald-500'
                    : backendOk === false
                    ? 'bg-red-500'
                    : 'bg-slate-300'
                }`}
              />
              <span className="font-medium text-slate-700">
                Backend: {backendOk === true ? 'Online' : backendOk === false ? 'Offline' : 'Checking...'}
              </span>
            </div>

            {contractExplorerUrl && (
              <a
                href={contractExplorerUrl}
                target="_blank"
                rel="noreferrer"
                className="font-medium text-blue-600 hover:underline"
              >
                Contract ({shortHex(chainStatus.contractAddress)}) ↗
              </a>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6">
        {/* Global Busy & Error */}
        {isBusy && (
          <div className="rounded-md border border-blue-200 bg-blue-50 px-4 py-2.5">
            <LoadingSpinner label={busyLabel} />
          </div>
        )}
        <ErrorAlert message={errorMsg} onDismiss={() => setErrorMsg('')} />

        {/* Try the demo panel */}
        <section className="rounded-lg border border-blue-200 bg-blue-50/70 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900">Try the demo</h2>
              <p className="text-xs text-slate-600">
                Free hosting: the first load can take about a minute, and local data resets when the server restarts; blockchain records on Avalanche Fuji are permanent. Synthetic data, testnet prototype.
              </p>
            </div>
            <a
              href={`${API_BASE}/api/demo/sample-invoices`}
              download
              className="shrink-0 rounded-md bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-blue-700"
            >
              Download fresh demo invoices (creates a new on-chain invoice each time)
            </a>
          </div>
          <ol className="grid gap-1.5 text-xs text-slate-700 sm:grid-cols-2 lg:grid-cols-3 list-decimal list-inside">
            <li>Role <b>Bank A</b>: upload <code>01_original</code>, Analyze, Register.</li>
            <li>Request <code>40000</code>, Approve.</li>
            <li>Upload <code>03_modified_number</code>, Analyze; switch to <b>Bank B</b> and Flag Duplicate.</li>
            <li>Upload <code>04_modified_amount_date</code>, Analyze, Flag Duplicate.</li>
            <li>As <b>Bank B</b> request <code>50000</code>: the contract rejects it.</li>
            <li>Request <code>30000</code>, Approve.</li>
          </ol>
        </section>

        {/* 2. Role Selector */}
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3">
          <div>
            <label htmlFor="role-select" className="block text-sm font-semibold text-slate-800">
              Demo role selector - not authentication
            </label>
            <p className="text-xs text-slate-500">
              Bank A / Bank B signs on-chain transactions via the backend demo wallet.
            </p>
          </div>
          <select
            id="role-select"
            value={role}
            onChange={(e) => handleRoleChange(e.target.value)}
            disabled={isBusy}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800"
          >
            {ROLES.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </section>

        {/* 3. Dashboard Strip */}
        <section className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          <div className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="text-xs text-slate-500">Documents</div>
            <div className="mt-1 text-xl font-bold">{stats ? stats.documents_total : '—'}</div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="text-xs text-slate-500">Duplicates Detected</div>
            <div className="mt-1 text-xl font-bold text-orange-600">
              {stats ? stats.duplicate_attempts_detected : '—'}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="text-xs text-slate-500">Total Approved</div>
            <div className="mt-1 text-xl font-bold text-emerald-700">
              {stats ? formatCents(stats.total_approved_cents) : '—'}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="text-xs text-slate-500">Transactions</div>
            <div className="mt-1 text-xs text-slate-700 space-y-0.5">
              {stats ? (
                <>
                  <div>Confirmed: <b>{stats.transactions_by_status?.CONFIRMED ?? 0}</b></div>
                  <div>Pending: <b>{(stats.transactions_by_status?.PENDING ?? 0) + (stats.transactions_by_status?.PENDING_UNKNOWN ?? 0)}</b> · Failed: <b>{stats.transactions_by_status?.FAILED ?? 0}</b></div>
                </>
              ) : '—'}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="text-xs text-slate-500">Risk Counts</div>
            <div className="mt-1 text-xs text-slate-700 space-y-0.5">
              {stats ? (
                <>
                  <div>LOW: <b>{stats.risk_counts?.LOW ?? 0}</b> · MED: <b>{stats.risk_counts?.MEDIUM ?? 0}</b></div>
                  <div>HIGH: <b>{stats.risk_counts?.HIGH ?? 0}</b> · CRIT: <b>{stats.risk_counts?.CRITICAL ?? 0}</b></div>
                </>
              ) : '—'}
            </div>
          </div>
        </section>

        {/* 4. Upload & AI Analysis */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-4">
          <h2 className="text-base font-bold text-slate-900">1. Upload &amp; AI Analysis</h2>

          <div className="grid gap-4 md:grid-cols-2">
            <form onSubmit={handleUpload} className="flex flex-wrap items-center gap-2">
              <input
                type="file"
                accept=".pdf,application/pdf"
                disabled={isBusy}
                onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
                className="text-sm text-slate-700 file:mr-3 file:rounded file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-slate-800 hover:file:bg-slate-200"
              />
              <button
                type="submit"
                disabled={isBusy || !selectedFile}
                className="rounded bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
              >
                Upload PDF
              </button>
            </form>

            <div className="flex items-center gap-2">
              <label htmlFor="doc-select" className="text-xs font-medium text-slate-600 shrink-0">
                Recent Documents:
              </label>
              <select
                id="doc-select"
                disabled={isBusy}
                value={selectedDoc?.document_id || ''}
                onChange={(e) => e.target.value && handleSelectDocument(Number(e.target.value))}
                className="w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
              >
                <option value="">-- Select uploaded document --</option>
                {documents.map((d) => (
                  <option key={d.document_id} value={d.document_id}>
                    #{d.document_id} · {d.filename} ({d.status})
                  </option>
                ))}
              </select>
            </div>
          </div>

          {selectedDoc && (
            <div className="rounded border border-slate-200 bg-slate-50 p-3 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm">
                  <span className="font-semibold">#{selectedDoc.document_id} {selectedDoc.filename}</span>
                  <span className="ml-2 text-xs text-slate-500">
                    Key: <code className="bg-white px-1 rounded border">{shortHex(selectedDoc.invoice_key)}</code>
                  </span>
                </div>
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={handleAnalyze}
                  className="rounded bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  Analyze (with Fuji Check)
                </button>
              </div>

              {selectedDoc.fields && (
                <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
                  <div><span className="text-slate-500">Invoice #:</span> <b>{selectedDoc.fields.invoice_number || '—'}</b></div>
                  <div><span className="text-slate-500">Supplier:</span> <b>{selectedDoc.fields.supplier_id}</b> ({selectedDoc.fields.supplier_name})</div>
                  <div><span className="text-slate-500">Buyer:</span> <b>{selectedDoc.fields.buyer_id}</b> ({selectedDoc.fields.buyer_name})</div>
                  <div><span className="text-slate-500">Total:</span> <b>{formatCents(selectedDoc.fields.total_amount_cents)}</b></div>
                  <div><span className="text-slate-500">Tax:</span> {formatCents(selectedDoc.fields.tax_amount_cents)}</div>
                  <div><span className="text-slate-500">Invoice Date:</span> {selectedDoc.fields.invoice_date || '—'}</div>
                  <div><span className="text-slate-500">Due Date:</span> {selectedDoc.fields.due_date || '—'}</div>
                  <div><span className="text-slate-500">Currency:</span> {selectedDoc.fields.currency || '—'}</div>
                </div>
              )}
            </div>
          )}

          {analysis && (
            <div className="rounded border border-slate-200 bg-white p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-3">
                  <span className="text-sm font-bold">Risk Score: {analysis.risk_score}/100</span>
                  <StatusBadge value={analysis.risk_level} />
                  <StatusBadge value={analysis.duplicate_type} />
                  {analysis.duplicate_similarity !== null && analysis.duplicate_similarity !== undefined && (
                    <span className="text-xs font-medium text-slate-700">
                      Similarity: <b>{(analysis.duplicate_similarity * 100).toFixed(1)}%</b>
                    </span>
                  )}
                </div>
                <span className="text-xs font-semibold text-slate-700">
                  Recommendation: {analysis.recommendation}
                </span>
              </div>

              {analysis.matched_invoice_key && (
                <div className="text-xs text-slate-700">
                  Matched Document #{analysis.matched_document_id} · Original Key:{' '}
                  <code className="rounded bg-slate-100 px-1 py-0.5">{analysis.matched_invoice_key}</code>
                </div>
              )}

              {analysis.matching_fields?.length > 0 && (
                <div className="text-xs">
                  <span className="font-semibold text-slate-700">Matching fields: </span>
                  {analysis.matching_fields.join(', ')}
                </div>
              )}

              {analysis.differences?.length > 0 && (
                <div className="text-xs">
                  <span className="font-semibold text-slate-700">Differences: </span>
                  {analysis.differences.map((d, idx) => (
                    <span key={idx} className="mr-3 inline-block rounded bg-slate-100 px-1.5 py-0.5">
                      <b>{d.field}</b>: {String(d.a ?? '—')} vs {String(d.b ?? '—')}
                    </span>
                  ))}
                </div>
              )}

              {analysis.detected_anomalies?.length > 0 && (
                <div className="space-y-1">
                  <div className="text-xs font-semibold text-red-700">Detected Anomalies:</div>
                  <ul className="list-disc pl-5 text-xs text-red-800 space-y-0.5">
                    {analysis.detected_anomalies.map((a, i) => (
                      <li key={i}>
                        <b>{a.code}</b> (+{a.points} pts): {a.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {analysis.explanation?.length > 0 && (
                <div className="space-y-1">
                  <div className="text-xs font-semibold text-slate-700">Explanation:</div>
                  <ul className="list-disc pl-5 text-xs text-slate-600 space-y-0.5">
                    {analysis.explanation.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}

              {analysis.blockchain_verification && (
                <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
                  <span className="font-semibold">Blockchain Verification (separate from score): </span>
                  {analysis.blockchain_verification.available ? (
                    <span>
                      Available · Exists: <b>{String(analysis.blockchain_verification.exists)}</b> ·
                      Status: <b>{String(analysis.blockchain_verification.status)}</b> ·
                      Remaining Capacity: <b>{formatCents(analysis.blockchain_verification.remaining_capacity_cents)}</b>
                    </span>
                  ) : (
                    <span className="text-amber-700">
                      Unavailable ({analysis.blockchain_verification.error || 'RPC error'})
                    </span>
                  )}
                </div>
              )}

              <p className="text-[11px] italic text-slate-500">{analysis.disclaimer}</p>
            </div>
          )}
        </section>

        {/* 5. Blockchain Actions */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-bold text-slate-900">2. Blockchain Actions</h2>
            {activeInvoiceKey && (
              <div className="text-xs">
                {usingMatchedKey && (
                  <span className="mr-2 rounded bg-orange-100 px-2 py-0.5 font-semibold text-orange-800 border border-orange-200">
                    Using original invoice key (matched duplicate)
                  </span>
                )}
                <code className="rounded bg-slate-100 px-1.5 py-0.5">{shortHex(activeInvoiceKey)}</code>
              </div>
            )}
          </div>

          {!activeBank && (
            <div className="text-xs font-medium text-amber-700">
              Switch role to <b>Bank A</b> or <b>Bank B</b> above to execute on-chain transactions.
            </div>
          )}

          <div className="flex flex-wrap items-end gap-3">
            <button
              type="button"
              disabled={isBusy || !activeBank || !activeInvoiceKey}
              onClick={handleRegister}
              className="rounded bg-slate-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-900 disabled:opacity-50"
            >
              Register (80% adv)
            </button>

            <div className="flex items-end gap-1.5">
              <div>
                <label htmlFor="amt-input" className="block text-[11px] text-slate-500">
                  Amount ($)
                </label>
                <input
                  id="amt-input"
                  type="text"
                  value={amountDollars}
                  disabled={isBusy}
                  onChange={(e) => setAmountDollars(e.target.value)}
                  className="w-28 rounded border border-slate-300 px-2 py-1 text-xs"
                  placeholder="40000"
                />
              </div>
              <button
                type="button"
                disabled={isBusy || !activeBank || !activeInvoiceKey}
                onClick={handleRequestFinancing}
                className="rounded bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
              >
                Request Financing
              </button>
            </div>

            <div className="flex items-end gap-1.5">
              <div>
                <label htmlFor="req-id-input" className="block text-[11px] text-slate-500">
                  Request ID
                </label>
                <input
                  id="req-id-input"
                  type="number"
                  min="1"
                  value={requestIdInput}
                  disabled={isBusy}
                  onChange={(e) => setRequestIdInput(e.target.value)}
                  className="w-20 rounded border border-slate-300 px-2 py-1 text-xs"
                  placeholder="1"
                />
              </div>
              <button
                type="button"
                disabled={isBusy || !activeBank || !activeInvoiceKey}
                onClick={handleApprove}
                className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                Approve
              </button>
              <button
                type="button"
                disabled={isBusy || !activeBank || !activeInvoiceKey}
                onClick={handleReject}
                className="rounded bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
              >
                Reject
              </button>
            </div>

            <button
              type="button"
              disabled={isBusy || !activeBank || !activeInvoiceKey || analysis?.duplicate_similarity == null}
              onClick={handleFlagDuplicate}
              className="rounded bg-orange-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-orange-700 disabled:opacity-50"
            >
              Flag Duplicate
            </button>
          </div>

          {actionResults.length > 0 && (
            <div className="space-y-2">
              {actionResults.map((res) => {
                const isContractRejected = res.request_status === 'REJECTED_BY_CONTRACT';
                return (
                  <div
                    key={res.id}
                    className={`rounded border p-3 text-xs ${
                      isContractRejected
                        ? 'border-red-300 bg-red-50 text-red-900'
                        : 'border-slate-200 bg-slate-50 text-slate-800'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-bold">{res.action}</span>
                        <span className="text-slate-500">({res.bank})</span>
                        <StatusBadge value={res.status} />
                        {res.request_status && <StatusBadge value={res.request_status} />}
                        {isContractRejected && (
                          <span className="font-bold text-red-700">
                            CONTRACT REJECTION: {res.reject_reason}
                          </span>
                        )}
                      </div>
                      {res.explorer_url && (
                        <a
                          href={res.explorer_url}
                          target="_blank"
                          rel="noreferrer"
                          className="font-semibold text-blue-600 hover:underline"
                        >
                          {shortHex(res.tx_hash)} ↗
                        </a>
                      )}
                    </div>
                    <div className="mt-1 flex flex-wrap gap-4 text-[11px] text-slate-600">
                      {res.block_number != null && <span>Block: {res.block_number}</span>}
                      {res.request_id != null && <span>Request ID: {res.request_id}</span>}
                      {res.max_financeable_cents != null && (
                        <span>Max Financeable: {formatCents(res.max_financeable_cents)}</span>
                      )}
                      {res.remaining_capacity_cents != null && (
                        <span>Remaining Capacity: {formatCents(res.remaining_capacity_cents)}</span>
                      )}
                      {res.duplicate_attempts != null && (
                        <span>Duplicate Attempts: {res.duplicate_attempts}</span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* 6. On-Chain Status Panel */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold text-slate-900">3. On-Chain Status</h2>
            {activeInvoiceKey && (
              <button
                type="button"
                disabled={isBusy}
                onClick={() => refreshOnChainState(activeInvoiceKey)}
                className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-50"
              >
                Refresh Chain
              </button>
            )}
          </div>

          {!activeInvoiceKey && (
            <p className="text-xs text-slate-500">Select or upload a document to inspect its on-chain state.</p>
          )}
          {onChainError && (
            <p className="text-xs text-slate-600">On-chain lookup: {onChainError}</p>
          )}
          {onChainInvoice && (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-5">
                <div className="rounded bg-slate-50 p-2 border border-slate-200">
                  <div className="text-slate-500">Invoice Value</div>
                  <div className="font-bold">{formatCents(onChainInvoice.invoiceValue)}</div>
                </div>
                <div className="rounded bg-slate-50 p-2 border border-slate-200">
                  <div className="text-slate-500">Max Financeable</div>
                  <div className="font-bold">{formatCents(onChainInvoice.maxFinanceable)}</div>
                </div>
                <div className="rounded bg-slate-50 p-2 border border-slate-200">
                  <div className="text-slate-500">Total Financed</div>
                  <div className="font-bold text-emerald-700">{formatCents(onChainInvoice.totalFinanced)}</div>
                </div>
                <div className="rounded bg-slate-50 p-2 border border-slate-200">
                  <div className="text-slate-500">Remaining Capacity</div>
                  <div className="font-bold text-blue-700">
                    {formatCents(onChainCapacity?.remainingCapacity ?? onChainInvoice.remainingCapacity)}
                  </div>
                </div>
                <div className="rounded bg-slate-50 p-2 border border-slate-200">
                  <div className="text-slate-500">Duplicate Attempts</div>
                  <div className="font-bold text-orange-700">
                    {onChainCapacity?.duplicateAttempts ?? onChainInvoice.duplicateAttempts ?? 0}
                  </div>
                </div>
              </div>

              <div>
                <h3 className="mb-1.5 text-xs font-semibold text-slate-700">Financing History</h3>
                {onChainHistory.length === 0 ? (
                  <p className="text-xs text-slate-500">No financing requests recorded on-chain yet.</p>
                ) : (
                  <div className="space-y-1">
                    {onChainHistory.map((h) => {
                      const st = mapHistoryStatus(h.status);
                      const reason = mapRejectReason(h.reason);
                      return (
                        <div
                          key={h.requestId}
                          className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 px-3 py-1.5 text-xs"
                        >
                          <div className="flex items-center gap-2">
                            <span className="font-semibold">Req #{h.requestId}</span>
                            <span>{formatCents(h.amount)}</span>
                            <StatusBadge value={st} />
                            {reason && reason !== 'NONE' && (
                              <span className="font-semibold text-red-700">({reason})</span>
                            )}
                          </div>
                          <span className="text-slate-500">{shortHex(h.institution)}</span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          )}
        </section>

        {/* 7. Recent Transactions Table */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-base font-bold text-slate-900">4. Recent Transactions</h2>
          {transactions.length === 0 ? (
            <p className="text-xs text-slate-500">No transactions recorded yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 text-slate-500">
                  <tr>
                    <th className="py-2 pr-3">Action</th>
                    <th className="py-2 pr-3">Bank</th>
                    <th className="py-2 pr-3">Invoice Key</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3">Block</th>
                    <th className="py-2">Explorer</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {transactions.map((tx) => (
                    <tr key={tx.id}>
                      <td className="py-2 pr-3 font-medium">{tx.action || '—'}</td>
                      <td className="py-2 pr-3">{tx.bank}</td>
                      <td className="py-2 pr-3 font-mono">{shortHex(tx.invoice_key)}</td>
                      <td className="py-2 pr-3"><StatusBadge value={tx.status} /></td>
                      <td className="py-2 pr-3">{tx.block_number ?? '—'}</td>
                      <td className="py-2">
                        <a
                          href={tx.explorer_url}
                          target="_blank"
                          rel="noreferrer"
                          className="font-mono text-blue-600 hover:underline"
                        >
                          {shortHex(tx.tx_hash)} ↗
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
