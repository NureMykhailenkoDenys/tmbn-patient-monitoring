require("@nomicfoundation/hardhat-toolbox");
require("dotenv").config({ path: require("path").join(__dirname, "..", ".env"), quiet: true });

const env = process.env;
// у Sepolia: адміністратор, автор кампанії, два вкладники – ключі лише з .env
const keys = ["DEPLOYER", "DOCTOR", "PATIENT", "KEEPER"].map((n) => env[`${n}_PRIVATE_KEY`]).filter(Boolean);

module.exports = {
  solidity: { version: "0.8.28", settings: { optimizer: { enabled: true, runs: 200 } } },
  networks: {
    localhost: { url: "http://127.0.0.1:8545" },
    sepolia: { url: env.SEPOLIA_RPC_URL || "https://ethereum-sepolia-rpc.publicnode.com", accounts: keys, chainId: 11155111 },
  },
  etherscan: { apiKey: env.ETHERSCAN_API_KEY || "" },
  sourcify: { enabled: false },
  gasReporter: { enabled: !!env.REPORT_GAS, currency: "USD", outputFile: "gas-report.txt", noColors: true },
};
