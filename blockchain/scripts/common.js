const fs = require("fs");
const path = require("path");
const { ethers, network } = require("hardhat");

const FILE = () => path.join(__dirname, "..", "deployments", `${network.name}.json`);

function load() {
  return JSON.parse(fs.readFileSync(FILE(), "utf8"));
}

function save(d) {
  fs.mkdirSync(path.dirname(FILE()), { recursive: true });
  fs.writeFileSync(FILE(), JSON.stringify(d, null, 2));
}

/// Підписанти за ролями: у локальній мережі – тестові акаунти Hardhat, у Sepolia – ключі з .env
async function signers() {
  const [admin, oracle, doctor, duty1, duty2, patient, keeper] = await ethers.getSigners();
  return { admin, oracle, doctor, duty1, duty2, patient, keeper };
}

async function contracts() {
  const d = load();
  return {
    d,
    registry: await ethers.getContractAt("DeviceRegistry", d.DeviceRegistry),
    careLog: await ethers.getContractAt("CareLog", d.CareLog),
    alerts: await ethers.getContractAt("AlertManager", d.AlertManager),
  };
}

const explorer = (tx) => (network.name === "sepolia" ? `https://sepolia.etherscan.io/tx/${tx}` : tx);

async function send(label, txp) {
  const t0 = Date.now();
  const tx = await txp;
  const r = await tx.wait();
  console.log(`${label.padEnd(26)} газ ${String(r.gasUsed).padStart(7)}  ${((Date.now() - t0) / 1000).toFixed(1)} с  ${explorer(tx.hash)}`);
  return r;
}

/// Публічний RPC балансує запити між вузлами, і частина їх відстає на блок-два. Повторює читання, доки
/// відповідь не задовольнить умову ok; помилки відсталого вузла ігноруються.
async function settled(read, ok = () => true) {
  const need = network.name === "sepolia" ? 3 : 1;   // кілька відповідей поспіль – ймовірно, від різних вузлів
  for (let k = 0, hits = 0; k < 60; k++) {
    try {
      const v = await read();
      hits = ok(v) ? hits + 1 : 0;
      if (hits >= need) return v;
    } catch { hits = 0; /* вузол ще не бачить нового блоку */ }
    await new Promise((r) => setTimeout(r, network.name === "sepolia" ? 3000 : 50));
  }
  throw new Error("вузол RPC не повернув очікуваний стан");
}

module.exports = { settled, load, save, signers, contracts, send, explorer };
