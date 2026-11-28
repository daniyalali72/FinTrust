const { ethers, network, artifacts } = require("hardhat");
const fs = require("fs");
const path = require("path");
require("dotenv").config();

async function main() {
  console.log("=================================================");
  console.log(`Starting deployment on network: ${network.name}`);
  console.log("=================================================");

  const [deployer] = await ethers.getSigners();
  if (!deployer) {
    throw new Error("No deployer signer found. Please check your network config or private keys.");
  }

  const deployerAddress = await deployer.getAddress();
  const balance = await ethers.provider.getBalance(deployerAddress);
  console.log(`Deployer address : ${deployerAddress}`);
  console.log(`Deployer balance : ${ethers.formatEther(balance)} AVAX`);

  // Resolve Bank A and Bank B addresses
  let bankAAddress;
  let bankBAddress;

  if (process.env.BANK_A_PRIVATE_KEY) {
    const rawKey = process.env.BANK_A_PRIVATE_KEY.trim();
    const formattedKey = rawKey.startsWith("0x") ? rawKey : `0x${rawKey}`;
    bankAAddress = new ethers.Wallet(formattedKey).address;
  } else {
    const signers = await ethers.getSigners();
    bankAAddress = signers[1] ? await signers[1].getAddress() : ethers.Wallet.createRandom().address;
    console.log(`[Notice] BANK_A_PRIVATE_KEY not set. Using derived/mock address: ${bankAAddress}`);
  }

  if (process.env.BANK_B_PRIVATE_KEY) {
    const rawKey = process.env.BANK_B_PRIVATE_KEY.trim();
    const formattedKey = rawKey.startsWith("0x") ? rawKey : `0x${rawKey}`;
    bankBAddress = new ethers.Wallet(formattedKey).address;
  } else {
    const signers = await ethers.getSigners();
    bankBAddress = signers[2] ? await signers[2].getAddress() : ethers.Wallet.createRandom().address;
    console.log(`[Notice] BANK_B_PRIVATE_KEY not set. Using derived/mock address: ${bankBAddress}`);
  }

  // 1. Deploy InvoiceRegistry
  console.log("\n1. Deploying InvoiceRegistry contract...");
  const InvoiceRegistry = await ethers.getContractFactory("InvoiceRegistry");
  const invoiceRegistry = await InvoiceRegistry.deploy(deployerAddress);
  await invoiceRegistry.waitForDeployment();

  const contractAddress = await invoiceRegistry.getAddress();
  const deployTxHash = invoiceRegistry.deploymentTransaction()?.hash;
  console.log(`InvoiceRegistry deployed to: ${contractAddress}`);
  if (deployTxHash) {
    console.log(`Deployment Tx: ${deployTxHash}`);
  }

  // 2. Authorize Bank A
  console.log(`\n2. Authorizing Bank A (${bankAAddress}) with ID "BANK-A"...`);
  const txAuthA = await invoiceRegistry.authorizeInstitution(bankAAddress, "BANK-A");
  await txAuthA.wait();
  console.log(`Bank A authorized. Tx: ${txAuthA.hash}`);

  // 3. Authorize Bank B
  console.log(`\n3. Authorizing Bank B (${bankBAddress}) with ID "BANK-B"...`);
  const txAuthB = await invoiceRegistry.authorizeInstitution(bankBAddress, "BANK-B");
  await txAuthB.wait();
  console.log(`Bank B authorized. Tx: ${txAuthB.hash}`);

  // 4. Save deployment manifest
  const chainId = (await ethers.provider.getNetwork()).chainId;
  const deploymentInfo = {
    network: network.name,
    chainId: Number(chainId),
    contractAddress: contractAddress,
    deployer: deployerAddress,
    bankA: bankAAddress,
    bankB: bankBAddress,
    deployedAt: new Date().toISOString(),
  };

  const deploymentsDir = path.join(__dirname, "../deployments");
  fs.mkdirSync(deploymentsDir, { recursive: true });
  const deploymentFilePath = path.join(deploymentsDir, `${network.name}.json`);
  fs.writeFileSync(deploymentFilePath, JSON.stringify(deploymentInfo, null, 2));
  console.log(`\nDeployment manifest saved to: ${deploymentFilePath}`);

  // 5. Copy ABI to shared/InvoiceRegistry.abi.json
  const sharedDir = path.join(__dirname, "../shared");
  fs.mkdirSync(sharedDir, { recursive: true });
  const artifact = await hre.artifacts.readArtifact("InvoiceRegistry");
  const abiPath = path.join(sharedDir, "InvoiceRegistry.abi.json");
  fs.writeFileSync(abiPath, JSON.stringify(artifact.abi, null, 2));
  console.log(`Contract ABI saved to: ${abiPath}`);

  // 6. Print Explorer link
  const explorerBaseUrl = process.env.EXPLORER_BASE_URL || "https://testnet.snowscan.xyz";
  console.log("\n=================================================");
  console.log(`Contract Explorer: ${explorerBaseUrl}/address/${contractAddress}`);
  console.log("=================================================");

  return deploymentInfo;
}

if (require.main === module) {
  main()
    .then(() => process.exit(0))
    .catch((error) => {
      console.error("Deployment failed:", error);
      process.exit(1);
    });
}

module.exports = main;
