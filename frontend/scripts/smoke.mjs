/**
 * Integration smoke test for frontend/ against the real running backend at http://localhost:8000.
 * Imports the exact same money & parsing helpers used by the React UI.
 * Never calls any blockchain write endpoint.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { dollarsToCents, formatCents } from '../src/utils/money.js';
import { mapHistoryStatus, mapRejectReason, parseAnalysisRecord } from '../src/utils/parsers.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_DIR = path.resolve(__dirname, '..');
const PROJECT_ROOT = path.resolve(FRONTEND_DIR, '..');

const API_BASE = (process.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/+$/, '');
const REAL_INVOICE_KEY = '0x656c0c40942a981500f6420c8f4ef56886728b5ed30674ea30268263df32ec09';

let passed = 0;
let failed = 0;

function pass(name, detail = '') {
  passed += 1;
  console.log(`PASS: ${name}${detail ? ` (${detail})` : ''}`);
}

function fail(name, err) {
  failed += 1;
  const msg = err instanceof Error ? err.message : String(err);
  console.error(`FAIL: ${name} -> ${msg}`);
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

async function fetchJson(urlPath, options = {}) {
  const res = await fetch(`${API_BASE}${urlPath}`, options);
  const text = await res.text();
  let json = null;
  try {
    json = text ? JSON.parse(text) : null;
  } catch {
    json = text;
  }
  return { status: res.status, headers: res.headers, data: json };
}

async function run() {
  // 1. Money helpers
  try {
    const formatted = formatCents(10000000);
    assert(formatted === '$100,000.00', `expected $100,000.00, got ${formatted}`);
    const cents = dollarsToCents('40000');
    assert(cents === 4000000 && Number.isInteger(cents), `expected 4000000 int, got ${cents}`);
    pass('money helpers (formatCents & dollarsToCents)', `${formatted}, ${cents} cents`);
  } catch (e) {
    fail('money helpers', e);
  }

  // 2. GET /health
  try {
    const { status, data } = await fetchJson('/health');
    assert(status === 200, `HTTP ${status}`);
    assert(data && data.status === 'ok', `unexpected body ${JSON.stringify(data)}`);
    pass('GET /health', JSON.stringify(data));
  } catch (e) {
    fail('GET /health', e);
  }

  // 3. GET /api/blockchain/status
  try {
    const { status, data } = await fetchJson('/api/blockchain/status');
    assert(status === 200, `HTTP ${status}`);
    assert(typeof data.contractAddress === 'string' && data.contractAddress.startsWith('0x'), 'missing contractAddress');
    assert(data.chainId === 43113, `expected chainId 43113, got ${data.chainId}`);
    assert(data.connected === true, `expected connected=true, got ${data.connected}`);
    pass('GET /api/blockchain/status', `${data.network} chainId=${data.chainId} contract=${data.contractAddress}`);
  } catch (e) {
    fail('GET /api/blockchain/status', e);
  }

  // 4. GET /api/dashboard/stats, /api/transactions?limit=5, /api/registry/invoices, /api/documents
  try {
    const stats = await fetchJson('/api/dashboard/stats');
    assert(stats.status === 200, `stats HTTP ${stats.status}`);
    for (const k of ['documents_total', 'duplicate_attempts_detected', 'total_approved_cents', 'transactions_by_status', 'risk_counts']) {
      assert(k in stats.data, `stats missing ${k}`);
    }

    const txs = await fetchJson('/api/transactions?limit=5');
    assert(txs.status === 200 && Array.isArray(txs.data), `transactions HTTP ${txs.status}`);
    if (txs.data.length > 0) {
      for (const k of ['id', 'action', 'bank', 'invoice_key', 'tx_hash', 'status', 'block_number', 'explorer_url', 'created_at']) {
        assert(k in txs.data[0], `tx item missing ${k}`);
      }
    }

    const reg = await fetchJson('/api/registry/invoices');
    assert(reg.status === 200 && Array.isArray(reg.data), `registry HTTP ${reg.status}`);
    if (reg.data.length > 0) {
      for (const k of ['invoice_key', 'invoice_value_cents', 'max_financeable_cents', 'registered_by', 'created_at', 'tx_hash', 'explorer_url']) {
        assert(k in reg.data[0], `registry item missing ${k}`);
      }
    }

    const docs = await fetchJson('/api/documents');
    assert(docs.status === 200 && Array.isArray(docs.data), `documents HTTP ${docs.status}`);
    if (docs.data.length > 0) {
      for (const k of ['document_id', 'filename', 'file_sha256', 'fields', 'invoice_key', 'status']) {
        assert(k in docs.data[0], `document item missing ${k}`);
      }
    }
    pass('dashboard, transactions, registry, documents schemas');
  } catch (e) {
    fail('dashboard/transactions/registry/documents schemas', e);
  }

  // 5. Upload PDF from newest demo_runs/<ts>/invoices, analyze (check_chain=false), GET analysis
  let uploadedDocId = null;
  try {
    const demoRunsDir = path.join(PROJECT_ROOT, 'demo_runs');
    const runDirs = fs.readdirSync(demoRunsDir, { withFileTypes: true })
      .filter((d) => d.isDirectory())
      .map((d) => d.name)
      .sort()
      .reverse();
    assert(runDirs.length > 0, 'No directories under demo_runs/');
    const invoicesDir = path.join(demoRunsDir, runDirs[0], 'invoices');
    const pdfFiles = fs.readdirSync(invoicesDir).filter((f) => f.endsWith('.pdf')).sort();
    assert(pdfFiles.length > 0, `No PDFs in ${invoicesDir}`);
    const pdfPath = path.join(invoicesDir, pdfFiles[0]);
    const pdfBuf = fs.readFileSync(pdfPath);

    const form = new FormData();
    form.append('file', new Blob([pdfBuf], { type: 'application/pdf' }), pdfFiles[0]);
    form.append('uploaded_by', 'SUPPLIER');

    const up = await fetchJson('/api/documents/upload', { method: 'POST', body: form });
    assert(up.status === 200, `upload HTTP ${up.status}: ${JSON.stringify(up.data)}`);
    assert(typeof up.data.document_id === 'number', 'missing document_id');
    uploadedDocId = up.data.document_id;

    const an = await fetchJson(`/api/documents/${uploadedDocId}/analyze?check_chain=false`, { method: 'POST' });
    assert(an.status === 200, `analyze HTTP ${an.status}: ${JSON.stringify(an.data)}`);

    const rec = await fetchJson(`/api/documents/${uploadedDocId}/analysis`);
    assert(rec.status === 200, `get analysis HTTP ${rec.status}`);
    const parsed = parseAnalysisRecord(rec.data);
    assert(parsed && typeof parsed.risk_score === 'number', 'missing risk_score');
    assert(typeof parsed.risk_level === 'string', 'missing risk_level');
    assert(typeof parsed.duplicate_type === 'string', 'missing duplicate_type');
    assert(Array.isArray(parsed.detected_anomalies), 'missing detected_anomalies');
    assert(Array.isArray(parsed.explanation), 'missing explanation');
    assert(typeof parsed.recommendation === 'string', 'missing recommendation');
    pass(
      'upload + analyze(check_chain=false) + GET analysis',
      `doc_id=${uploadedDocId}, score=${parsed.risk_score}, level=${parsed.risk_level}, dup=${parsed.duplicate_type}`,
    );
  } catch (e) {
    fail('upload + analyze + GET analysis', e);
  }

  // 6. CORS preflight checks
  try {
    const targetId = uploadedDocId || 1;
    for (const [route, method] of [
      ['/api/documents/upload', 'POST'],
      [`/api/documents/${targetId}/fields`, 'PUT'],
    ]) {
      const res = await fetch(`${API_BASE}${route}`, {
        method: 'OPTIONS',
        headers: {
          Origin: 'http://localhost:5173',
          'Access-Control-Request-Method': method,
        },
      });
      const allowOrigin = res.headers.get('access-control-allow-origin');
      const allowMethods = res.headers.get('access-control-allow-methods');
      assert(allowOrigin === 'http://localhost:5173', `${route} allow-origin=${allowOrigin}`);
      assert(Boolean(allowMethods), `${route} missing access-control-allow-methods`);
    }

    const disallowed = await fetch(`${API_BASE}/api/documents/upload`, {
      method: 'OPTIONS',
      headers: {
        Origin: 'http://127.0.0.1:5173',
        'Access-Control-Request-Method': 'POST',
      },
    });
    const badOriginHeader = disallowed.headers.get('access-control-allow-origin');
    assert(badOriginHeader !== 'http://127.0.0.1:5173', `unexpectedly allowed http://127.0.0.1:5173`);
    pass('CORS preflight (localhost:5173 allowed, 127.0.0.1:5173 not allowed)', `127.0.0.1 header=${badOriginHeader}`);
  } catch (e) {
    fail('CORS preflight', e);
  }

  // 7. Real on-chain invoice verification (read-only)
  try {
    const [inv, cap, hist] = await Promise.all([
      fetchJson(`/api/invoices/${REAL_INVOICE_KEY}`),
      fetchJson(`/api/invoices/${REAL_INVOICE_KEY}/capacity`),
      fetchJson(`/api/invoices/${REAL_INVOICE_KEY}/history`),
    ]);
    assert(inv.status === 200, `invoice HTTP ${inv.status}`);
    assert(cap.status === 200, `capacity HTTP ${cap.status}`);
    assert(hist.status === 200 && Array.isArray(hist.data), `history HTTP ${hist.status}`);

    const statuses = hist.data.map((h) => mapHistoryStatus(h.status));
    const expected = ['APPROVED', 'REJECTED_BY_CONTRACT', 'APPROVED'];
    assert(JSON.stringify(statuses) === JSON.stringify(expected), `expected ${expected}, got ${statuses}`);

    const rejected = hist.data.find((h) => mapHistoryStatus(h.status) === 'REJECTED_BY_CONTRACT');
    const rejectReason = mapRejectReason(rejected.reason);
    assert(rejectReason === 'LIMIT_EXCEEDED', `expected LIMIT_EXCEEDED, got ${rejectReason}`);

    const totalFinancedStr = formatCents(inv.data.totalFinanced);
    const remainingCapStr = formatCents(cap.data.remainingCapacity);
    assert(totalFinancedStr === '$70,000.00', `expected $70,000.00, got ${totalFinancedStr}`);
    assert(remainingCapStr === '$10,000.00', `expected $10,000.00, got ${remainingCapStr}`);
    pass(
      'on-chain invoice read-only check',
      `statuses=${JSON.stringify(statuses)}, reason=${rejectReason}, financed=${totalFinancedStr}, remaining=${remainingCapStr}`,
    );
  } catch (e) {
    fail('on-chain invoice read-only check', e);
  }

  console.log(`\nSummary: ${passed} passed, ${failed} failed`);
  if (failed > 0) process.exit(1);
}

run().catch((err) => {
  console.error('Fatal error:', err);
  process.exit(1);
});
