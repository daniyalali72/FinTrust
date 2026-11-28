const { ethers, network } = require("hardhat");
const fs = require("fs");
const path = require("path");
require("dotenv").config();
const { computeInvoiceKey } = require("../lib/fingerprint");

// Human-readable formatting helpers
function formatCents(cents) {
  const num = Number(cents) / 100;
  return `$${num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

const INVOICE_STATUS_NAMES = ["NONE", "REGISTERED", "PARTIALLY_FINANCED", "FULLY_FINANCED"];
const REQUEST_STATUS_NAMES = ["PENDING", "APPROVED", "REJECTED_BY_CONTRACT", "REJECTED_BY_BANK"];
const REJECT_REASON_NAMES = ["NONE", "LIMIT_EXCEEDED", "INVOICE_FULLY_FINANCED"];

async function main() {
  console.log("================================================================================");
  console.log(`FinTrust Stage 1 - Live Demo Scenario on Network: ${network.name}`);
  console.log("================================================================================");

  const explorerBaseUrl = process.env.EXPLORER_BASE_URL || "https://testnet.snowscan.xyz";

  // 1. Load deployment details
  const deploymentFilePath = path.join(__dirname, `../deployments/${network.name}.json`);
  if (!fs.existsSync(deploymentFilePath)) {
    throw new Error(
      `Deployment file not found at: ${deploymentFilePath}.\nPlease deploy the contract first via "npm run deploy:${network.name}" or "npx hardhat run scripts/deploy.js --network ${network.name}".`
    );
  }

  const deployment = JSON.parse(fs.readFileSync(deploymentFilePath, "utf8"));
  const contractAddress = deployment.contractAddress;
  console.log(`Using InvoiceRegistry at: ${contractAddress}`);
  console.log(`Explorer Contract Link   : ${explorerBaseUrl}/address/${contractAddress}`);

  // Check if bytecode exists at address
  const code = await ethers.provider.getCode(contractAddress);
  if (!code || code === "0x") {
    throw new Error(
      `No contract bytecode found at ${contractAddress} on network "${network.name}".\nIf testing locally, please run "npm run node:local" in one terminal, deploy via "npm run deploy:local", and then run the demo.`
    );
  }

  const invoiceRegistry = await ethers.getContractAt("InvoiceRegistry", contractAddress);

  // 2. Setup signers
  const signers = await ethers.getSigners();
  let bankASigner;
  let bankBSigner;

  if (process.env.BANK_A_PRIVATE_KEY) {
    const rawKey = process.env.BANK_A_PRIVATE_KEY.trim();
    const formatted = rawKey.startsWith("0x") ? rawKey : `0x${rawKey}`;
    bankASigner = new ethers.Wallet(formatted, ethers.provider);
  } else if (signers.length > 1) {
    bankASigner = signers[1];
  } else {
    throw new Error("Missing BANK_A_PRIVATE_KEY in .env and no secondary signer available.");
  }

  if (process.env.BANK_B_PRIVATE_KEY) {
    const rawKey = process.env.BANK_B_PRIVATE_KEY.trim();
    const formatted = rawKey.startsWith("0x") ? rawKey : `0x${rawKey}`;
    bankBSigner = new ethers.Wallet(formatted, ethers.provider);
  } else if (signers.length > 2) {
    bankBSigner = signers[2];
  } else {
    throw new Error("Missing BANK_B_PRIVATE_KEY in .env and no tertiary signer available.");
  }

  const bankAAddress = await bankASigner.getAddress();
  const bankBAddress = await bankBSigner.getAddress();

  console.log(`Bank A Signer Address   : ${bankAAddress}`);
  console.log(`Bank B Signer Address   : ${bankBAddress}`);

  // Helper to log tx with explorer link
  async function logTx(stepTitle, txPromise) {
    console.log(`\n>>> STEP: ${stepTitle}`);
    const tx = await txPromise;
    console.log(`Transaction submitted: ${tx.hash}`);
    console.log(`Explorer Link        : ${explorerBaseUrl}/tx/${tx.hash}`);
    const receipt = await tx.wait();
    console.log(`Status               : Confirmed in block ${receipt.blockNumber} (Gas used: ${receipt.gasUsed})`);
    return receipt;
  }

  // 3. Register invoice with unique supplierId to ensure collision-free reruns
  const runId = Math.floor(1000 + Math.random() * 9000);
  const supplierId = `ACME-CORP-${runId}`;
  const buyerId = "GLOBAL-RETAIL-INC";
  const amountCents = 10_000_000n; // $100,000.00
  const currency = "USD";
  const invoiceDate = "2026-11-26";
  const advanceRateBps = 8000; // 80.00% -> max $80,000.00

  const invoiceKey = computeInvoiceKey({
    supplierId,
    buyerId,
    amountCents,
    currency,
    invoiceDate,
  });

  const docHash = ethers.keccak256(ethers.toUtf8Bytes(`Original PDF Content for Invoice ${supplierId}-INV-001`));

  console.log(`\nInvoice Parameters:`);
  console.log(`- Canonical Key      : ${invoiceKey}`);
  console.log(`- Supplier ID        : ${supplierId}`);
  console.log(`- Buyer ID           : ${buyerId}`);
  console.log(`- Invoice Value      : ${formatCents(amountCents)}`);
  console.log(`- Advance Rate       : ${advanceRateBps / 100}%`);
  console.log(`- Max Financeable    : ${formatCents(8_000_000n)}`);

  // Step 1: Register Invoice as Bank A
  await logTx(
    `Registering Invoice (Bank A)`,
    invoiceRegistry.connect(bankASigner).registerInvoice(invoiceKey, docHash, amountCents, advanceRateBps)
  );

  // Step 2: Bank A requests $40,000.00 financing
  const bankARequestAmount = 4_000_000n; // $40,000.00
  const req1Receipt = await logTx(
    `Bank A requests ${formatCents(bankARequestAmount)} financing`,
    invoiceRegistry.connect(bankASigner).requestFinancing(invoiceKey, bankARequestAmount)
  );

  // Find FinancingRequested event to extract requestId
  const req1Event = req1Receipt.logs
    .map((log) => {
      try {
        return invoiceRegistry.interface.parseLog(log);
      } catch {
        return null;
      }
    })
    .find((parsed) => parsed && parsed.name === "FinancingRequested");

  const requestId1 = req1Event ? req1Event.args.requestId : 1n;
  console.log(`Bank A Request ID created: ${requestId1}`);

  // Step 3: Bank A approves request 1
  await logTx(
    `Bank A approves Request ID #${requestId1} (${formatCents(bankARequestAmount)})`,
    invoiceRegistry.connect(bankASigner).approveFinancing(requestId1)
  );

  // Step 4: Off-chain AI flags duplicate attempt as Bank B (similarity 96.00%)
  const duplicateDocHash = ethers.keccak256(ethers.toUtf8Bytes(`Altered Document Scan for ${supplierId}`));
  await logTx(
    `Bank B flags duplicate attempt (AI Similarity: 96.00%)`,
    invoiceRegistry.connect(bankBSigner).flagDuplicateAttempt(invoiceKey, duplicateDocHash, 9600)
  );

  // Step 5: Bank B requests $50,000.00 (Exceeds remaining $40,000 limit -> Rejected by Contract)
  const bankBExcessAmount = 5_000_000n; // $50,000.00
  const req2Receipt = await logTx(
    `Bank B requests ${formatCents(bankBExcessAmount)} financing (EXPECT OVER-LIMIT REJECTION)`,
    invoiceRegistry.connect(bankBSigner).requestFinancing(invoiceKey, bankBExcessAmount)
  );

  const req2Event = req2Receipt.logs
    .map((log) => {
      try {
        return invoiceRegistry.interface.parseLog(log);
      } catch {
        return null;
      }
    })
    .find((parsed) => parsed && parsed.name === "FinancingRejected");

  if (req2Event) {
    console.log(
      `>>> ON-CHAIN REJECTION CONFIRMED: Request ID #${req2Event.args.requestId} rejected with reason: ${
        REJECT_REASON_NAMES[Number(req2Event.args.reason)]
      }`
    );
  }

  // Step 6: Bank B requests $30,000.00 (Fits inside remaining $40,000 -> Pending)
  const bankBValidAmount = 3_000_000n; // $30,000.00
  const req3Receipt = await logTx(
    `Bank B requests ${formatCents(bankBValidAmount)} financing (VALID)`,
    invoiceRegistry.connect(bankBSigner).requestFinancing(invoiceKey, bankBValidAmount)
  );

  const req3Event = req3Receipt.logs
    .map((log) => {
      try {
        return invoiceRegistry.interface.parseLog(log);
      } catch {
        return null;
      }
    })
    .find((parsed) => parsed && parsed.name === "FinancingRequested");

  const requestId3 = req3Event ? req3Event.args.requestId : 3n;
  console.log(`Bank B Request ID created: ${requestId3}`);

  // Step 7: Bank B approves request 3
  await logTx(
    `Bank B approves Request ID #${requestId3} (${formatCents(bankBValidAmount)})`,
    invoiceRegistry.connect(bankBSigner).approveFinancing(requestId3)
  );

  // 4. Print final status and financing history
  console.log("\n================================================================================");
  console.log("FINAL INVOICE AUDIT STATE");
  console.log("================================================================================");

  const [invoice, remainingCapacity] = await invoiceRegistry.getInvoiceStatus(invoiceKey);
  console.log(`Invoice Key           : ${invoiceKey}`);
  console.log(`Lifecycle Status      : ${INVOICE_STATUS_NAMES[Number(invoice.status)]}`);
  console.log(`Invoice Value         : ${formatCents(invoice.invoiceValue)}`);
  console.log(`Max Financeable (80%) : ${formatCents(invoice.maxFinanceable)}`);
  console.log(`Total Financed        : ${formatCents(invoice.totalFinanced)}`);
  console.log(`Total Reserved        : ${formatCents(invoice.totalReserved)}`);
  console.log(`Remaining Capacity    : ${formatCents(remainingCapacity)}`);
  console.log(`Duplicate Flags Count : ${invoice.duplicateAttempts}`);
  console.log(`Registered By         : ${invoice.registeredBy}`);

  console.log("\nFinancing History:");
  const history = await invoiceRegistry.getFinancingHistory(invoiceKey);
  history.forEach((req, idx) => {
    console.log(
      `  [#${idx + 1}] ID: ${req.id} | Bank: ${req.institution} | Amount: ${formatCents(req.amount)} | Status: ${
        REQUEST_STATUS_NAMES[Number(req.status)]
      } | Reason: ${REJECT_REASON_NAMES[Number(req.reason)]}`
    );
  });

  console.log("================================================================================");
  console.log("DEMO COMPLETED SUCCESSFULLY");
  console.log("================================================================================");
}

if (require.main === module) {
  main()
    .then(() => process.exit(0))
    .catch((error) => {
      console.error("\nDemo execution encountered an error:", error);
      process.exit(1);
    });
}

module.exports = main;
