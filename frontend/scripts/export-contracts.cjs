// Копіює ABI з артефактів Hardhat і адреси з deployments/<мережа>.json в src/contracts.json
const fs = require("fs");
const path = require("path");
const net = process.env.VITE_NETWORK || "localhost";
const bc = path.join(__dirname, "..", "..", "blockchain");
const abi = (n) => JSON.parse(fs.readFileSync(path.join(bc, "artifacts", "contracts", `${n}.sol`, `${n}.json`))).abi;
const d = JSON.parse(fs.readFileSync(path.join(bc, "deployments", `${net}.json`)));
const out = { network: net, chainId: d.chainId, deployment: d,
  abi: { DeviceRegistry: abi("DeviceRegistry"), CareLog: abi("CareLog"), AlertManager: abi("AlertManager") } };
fs.writeFileSync(path.join(__dirname, "..", "src", "contracts.json"), JSON.stringify(out));
console.log(`contracts.json: ${net}, chainId ${d.chainId}`);
