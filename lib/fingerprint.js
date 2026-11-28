const { keccak256, toUtf8Bytes } = require("ethers");

/**
 * Computes the canonical Keccak-256 fingerprint for an invoice.
 *
 * Canonicalization rules:
 * - supplierId, buyerId: trim, uppercase
 * - currency: trim, uppercase
 * - amountCents: non-negative integer, rendered as a decimal string without separators
 * - invoiceDate: ISO "YYYY-MM-DD"
 * - canonical string = supplierId + "|" + buyerId + "|" + amountCents + "|" + currency + "|" + invoiceDate
 * - key = keccak256(toUtf8Bytes(canonical string))
 *
 * Notice: The invoice number is intentionally omitted so re-uploaded invoices
 * with altered numbers map to the same on-chain record.
 *
 * @param {Object} params
 * @param {string} params.supplierId
 * @param {string} params.buyerId
 * @param {number|string|bigint} params.amountCents
 * @param {string} params.currency
 * @param {string} params.invoiceDate
 * @returns {string} 32-byte hex hash (bytes32)
 */
function computeInvoiceKey({ supplierId, buyerId, amountCents, currency, invoiceDate }) {
  if (!supplierId || !buyerId || !currency || !invoiceDate) {
    throw new Error("Missing required fields for invoice fingerprinting");
  }

  const cleanSupplierId = String(supplierId).trim().toUpperCase();
  const cleanBuyerId = String(buyerId).trim().toUpperCase();
  const cleanCurrency = String(currency).trim().toUpperCase();
  const cleanInvoiceDate = String(invoiceDate).trim();

  if (!/^\d{4}-\d{2}-\d{2}$/.test(cleanInvoiceDate)) {
    throw new Error(`Invalid invoiceDate format: "${cleanInvoiceDate}". Expected ISO YYYY-MM-DD.`);
  }

  // Parse and validate non-negative integer
  let amountBigInt;
  try {
    amountBigInt = BigInt(amountCents);
  } catch (err) {
    throw new Error(`Invalid amountCents: "${amountCents}". Must be a valid integer.`);
  }

  if (amountBigInt < 0n) {
    throw new Error(`amountCents cannot be negative: ${amountBigInt}`);
  }

  const cleanAmountStr = amountBigInt.toString(10);

  const canonicalString = `${cleanSupplierId}|${cleanBuyerId}|${cleanAmountStr}|${cleanCurrency}|${cleanInvoiceDate}`;
  return keccak256(toUtf8Bytes(canonicalString));
}

module.exports = {
  computeInvoiceKey,
};
