// Реєструє версії моделей (SHA-256 файлів з каталогу models) в AlertManager.
// npx hardhat run scripts/register_models.js --network localhost|sepolia
const fs = require("fs");
const path = require("path");
const { ethers } = require("hardhat");
const { contracts, send, settled } = require("./common");

async function main() {
  const { alerts } = await contracts();
  for (const name of ["xgb_v1.json", "cnn_v1.pt"]) {
    const version = ethers.sha256(fs.readFileSync(path.join(__dirname, "..", "..", "models", name)));
    if ((await alerts.getModel(version)).registeredAt === 0n) await send(`registerModel ${name}`, alerts.registerModel(version, name));
    await settled(() => alerts.getModel(version), (m) => m.active);
    console.log(`  версія ${version}`);
  }
  console.log("Версій у реєстрі:", (await alerts.modelVersions()).length);
}
main().catch((e) => { console.error(e); process.exit(1); });
