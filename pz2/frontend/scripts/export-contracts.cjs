const fs = require("fs");
const path = require("path");
const net = process.env.VITE_NETWORK || "localhost";
const root = path.join(__dirname, "..", "..");
const abi = (n) => JSON.parse(fs.readFileSync(path.join(root, "artifacts", "contracts", `${n}.sol`, `${n}.json`))).abi;
const d = JSON.parse(fs.readFileSync(path.join(root, "deployments", `${net}.json`)));
fs.writeFileSync(path.join(__dirname, "..", "src", "contracts.json"), JSON.stringify({ network: net, d,
  abi: { CreatorRegistry: abi("CreatorRegistry"), RewardToken: abi("RewardToken"), Crowdfunding: abi("Crowdfunding") } }));
console.log("contracts.json", net);
