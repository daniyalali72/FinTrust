const fs = require("fs");
const path = require("path");
const { computeInvoiceKey } = require("../lib/fingerprint");

const testInputs = [
  {
    supplierId: "SUPPLIER-ALPHA",
    buyerId: "BUYER-BETA",
    amountCents: 10000000,
    currency: "USD",
    invoiceDate: "2026-11-26",
  },
  {
    supplierId: " ACME-LOGISTICS ",
    buyerId: " mega-corp ",
    amountCents: "4500000",
    currency: " eur ",
    invoiceDate: "2026-10-15",
  },
  {
    supplierId: "TECH-SUPPLY-CO",
    buyerId: "ENTERPRISE-GLOBAL",
    amountCents: 500000,
    currency: "USD",
    invoiceDate: "2026-01-01",
  },
  {
    supplierId: "MICRO-CHIPS-LTD",
    buyerId: "AUTO-MAKER-INC",
    amountCents: 125000000,
    currency: "GBP",
    invoiceDate: "2026-05-20",
  },
  {
    supplierId: "RETAIL-WHOLESALE",
    buyerId: "DISTRIBUTOR-PRIME",
    amountCents: 9999,
    currency: "CAD",
    invoiceDate: "2026-12-31",
  },
];

const vectors = testInputs.map((input) => {
  return {
    input,
    expectedKey: computeInvoiceKey(input),
  };
});

const sharedDir = path.join(__dirname, "../shared");
fs.mkdirSync(sharedDir, { recursive: true });
const filePath = path.join(sharedDir, "fingerprint-vectors.json");
fs.writeFileSync(filePath, JSON.stringify(vectors, null, 2));

console.log(`Generated ${vectors.length} fingerprint test vectors at: ${filePath}`);
console.log(JSON.stringify(vectors, null, 2));
