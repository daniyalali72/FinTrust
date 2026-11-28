require("@nomicfoundation/hardhat-toolbox");
require("dotenv").config();

// Helper to sanitize private keys
function sanitizePrivateKey(key) {
  if (!key) return null;
  const trimmed = key.trim();
  if (!trimmed) return null;
  return trimmed.startsWith("0x") ? trimmed : `0x${trimmed}`;
}

const deployerKey = sanitizePrivateKey(process.env.DEPLOYER_PRIVATE_KEY);
const bankAKey = sanitizePrivateKey(process.env.BANK_A_PRIVATE_KEY);
const bankBKey = sanitizePrivateKey(process.env.BANK_B_PRIVATE_KEY);

// Include only keys that are provided
const fujiAccounts = [deployerKey, bankAKey, bankBKey].filter(Boolean);

/** @type import('hardhat/config').HardhatUserConfig */
module.exports = {
  solidity: {
    version: "0.8.24",
    settings: {
      optimizer: {
        enabled: true,
        runs: 200,
      },
      // Target paris evmVersion to ensure full compatibility with Avalanche Fuji C-Chain
      evmVersion: "paris",
    }
  },
  networks: {
    hardhat: {
      chainId: 31337,
    },
    localhost: {
      url: "http://127.0.0.1:8545",
      chainId: 31337,
    },
    fuji: {
      url: process.env.FUJI_RPC_URL || "https://api.avax-test.network/ext/bc/C/rpc",
      chainId: 43113,
      accounts: fujiAccounts.length > 0 ? fujiAccounts : undefined,
    },
  },
  paths: {
    sources: "./contracts",
    tests: "./test",
    cache: "./cache",
    artifacts: "./artifacts",
  },
};
