// E2: залежність газу від кількості записів у контракті та від розміру вхідних даних.
// npx hardhat run scripts/exp_gas_scaling.js   (вбудована мережа Hardhat)
const fs = require("fs");
const path = require("path");
const { ethers } = require("hardhat");

async function main() {
  const [admin, oracle, doctor, duty1, duty2, patient] = await ethers.getSigners();
  const reg = await ethers.deployContract("DeviceRegistry", [admin.address]);
  const care = await ethers.deployContract("CareLog", [admin.address]);
  const am = await ethers.deployContract("AlertManager", [admin.address, await reg.getAddress(), await care.getAddress(), 60, 60]);
  await reg.grantRole(await reg.DOCTOR_ROLE(), doctor.address);
  for (const d of [duty1, duty2]) { await reg.grantRole(await reg.DOCTOR_ROLE(), d.address); await reg.addDutyDoctor(d.address); }
  await care.grantRole(await care.ORACLE_ROLE(), oracle.address);
  await care.grantRole(await care.ALERT_MANAGER_ROLE(), await am.getAddress());
  await am.grantRole(await am.ORACLE_ROLE(), oracle.address);
  const dev = ethers.id("DEV");
  await reg.registerDevice(dev, patient.address);
  await reg.assignDoctor(patient.address, doctor.address);
  const model = ethers.sha256(ethers.toUtf8Bytes("m"));
  await am.registerModel(model, "m");
  const out = { raiseAlert: [], storeRecord: [], getAlertsView: [], registerModelByName: [], escalateBy: [] };
  const N = 300;
  for (let i = 1; i <= N; i++) {
    const h = ethers.sha256(ethers.toUtf8Bytes(`x${i}`));
    const r1 = await (await care.connect(oracle).storeRecord(h, patient.address)).wait();
    const r2 = await (await am.connect(oracle).raiseAlert(dev, 9000, 2, model, h)).wait();
    out.storeRecord.push([i, Number(r1.gasUsed)]);
    out.raiseAlert.push([i, Number(r2.gasUsed)]);
  }
  for (const lim of [1, 10, 25, 50, 100, 150, 200, 300]) {
    out.getAlertsView.push([lim, Number(await am.getAlerts.estimateGas(0, lim))]);
  }
  for (const len of [4, 16, 64, 128, 256, 512, 1024]) {
    const r = await (await am.registerModel(ethers.sha256(ethers.toUtf8Bytes(`n${len}`)), "a".repeat(len))).wait();
    out.registerModelByName.push([len, Number(r.gasUsed)]);
  }
  // газ ескалації залежно від номера ескалації (росте журнал реакцій тривоги)
  await ethers.provider.send("evm_increaseTime", [61]); await ethers.provider.send("evm_mine");
  for (let k = 1; k <= 3; k++) {
    const r = await (await am.escalate(1)).wait();
    out.escalateBy.push([k, Number(r.gasUsed)]);
    await ethers.provider.send("evm_increaseTime", [61]); await ethers.provider.send("evm_mine");
  }
  fs.writeFileSync(path.join(__dirname, "..", "..", "experiments", "results", "gas_scaling.json"), JSON.stringify(out));
  const s = (a) => a.map((x) => x[1]);
  console.log("raiseAlert перші/останні:", s(out.raiseAlert).slice(0, 3), s(out.raiseAlert).slice(-3));
  console.log("getAlerts:", out.getAlertsView, "\nname:", out.registerModelByName, "\nescalate:", out.escalateBy);
}
main().catch((e) => { console.error(e); process.exit(1); });
