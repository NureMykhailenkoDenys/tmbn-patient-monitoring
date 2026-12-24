// Фіксований сценарій для вимірювання газу кожної функції, що змінює стан.
// Запуск: npx hardhat run scripts/gas_bench.js  (результат – gas/<label>.json)
const fs = require("fs");
const path = require("path");
const { ethers, network } = require("hardhat");

async function main() {
  const label = process.env.LABEL || "current";
  const [admin, oracle, doctor, duty1, duty2, patient, other] = await ethers.getSigners();
  const gas = {};
  const rec = async (name, txp) => {
    const tx = await txp;
    const r = await tx.wait();
    gas[name] = gas[name] || [];
    gas[name].push(Number(r.gasUsed));
    return r;
  };
  const deployRec = async (name, args) => {
    const c = await ethers.deployContract(name, args);
    const r = await c.deploymentTransaction().wait();
    gas[`deploy:${name}`] = [Number(r.gasUsed)];
    return c;
  };
  const registry = await deployRec("DeviceRegistry", [admin.address]);
  const careLog = await deployRec("CareLog", [admin.address]);
  const alerts = await deployRec("AlertManager", [admin.address, await registry.getAddress(), await careLog.getAddress(), 120, 180]);

  await rec("grantRole", registry.grantRole(await registry.DOCTOR_ROLE(), doctor.address));
  await registry.grantRole(await registry.DOCTOR_ROLE(), duty1.address);
  await registry.grantRole(await registry.DOCTOR_ROLE(), duty2.address);
  await rec("addDutyDoctor", registry.addDutyDoctor(duty1.address));
  await rec("addDutyDoctor", registry.addDutyDoctor(duty2.address));
  await careLog.grantRole(await careLog.ORACLE_ROLE(), oracle.address);
  await careLog.grantRole(await careLog.ALERT_MANAGER_ROLE(), await alerts.getAddress());
  await alerts.grantRole(await alerts.ORACLE_ROLE(), oracle.address);
  const dev = ethers.id("ECG-PATCH-0001");
  await rec("registerDevice", registry.registerDevice(dev, patient.address));
  await rec("assignDoctor", registry.assignDoctor(patient.address, doctor.address));
  const model = ethers.sha256(ethers.toUtf8Bytes("model"));
  await rec("registerModel", alerts.registerModel(model, "xgb-v1"));
  await rec("grantConsent", careLog.connect(patient).grantConsent(doctor.address));

  for (let i = 0; i < 5; i++) {
    const h = ethers.sha256(ethers.toUtf8Bytes(`w${i}`));
    await rec("storeRecord", careLog.connect(oracle).storeRecord(h, patient.address));
    await rec("raiseAlert", alerts.connect(oracle).raiseAlert(dev, 9000, 2, model, h));
    const id = await alerts.alertCount();
    await rec("accessRecord", careLog.connect(doctor).accessRecord(h));
    if (i % 2 === 0) {
      await rec("acknowledge", alerts.connect(doctor).acknowledge(id));
      await rec("resolve", alerts.connect(doctor).resolve(id, i === 0, ethers.ZeroHash.replace("0x00", "0x01")));
    } else {
      await network.provider.send("evm_increaseTime", [121]);
      await network.provider.send("evm_mine");
      await rec("escalate", alerts.connect(other).escalate(id));
      const a = await alerts.getAlert(id);
      const duty = [duty1, duty2].find((d) => d.address === a.responder);
      await rec("acknowledge", alerts.connect(duty).acknowledge(id));
      await rec("resolve", alerts.connect(duty).resolve(id, true, ethers.id("note")));
    }
  }
  // три ескалації без відповіді, далі адміністратор призначає лікаря вручну
  const last = ethers.sha256(ethers.toUtf8Bytes("w-last"));
  await careLog.connect(oracle).storeRecord(last, patient.address);
  await alerts.connect(oracle).raiseAlert(dev, 9000, 2, model, last);
  const lastId = await alerts.alertCount();
  for (let i = 0; i < 4; i++) {
    await network.provider.send("evm_increaseTime", [181]);
    await network.provider.send("evm_mine");
    if (i < 3) await alerts.connect(other).escalate(lastId);
  }
  await rec("reassign", alerts.reassign(lastId, doctor.address));
  await rec("revokeConsent", careLog.connect(patient).revokeConsent(doctor.address));
  await rec("setTimeouts", alerts.setTimeouts(60, 90));
  await rec("deactivateModel", alerts.deactivateModel(model));
  await rec("removeDutyDoctor", registry.removeDutyDoctor(duty2.address));
  await rec("deactivateDevice", registry.deactivateDevice(dev));
  await rec("replaceOracle", alerts.replaceOracle(oracle.address, other.address));
  await rec("pause", alerts.pause());
  await rec("unpause", alerts.unpause());

  const out = {};
  for (const [k, v] of Object.entries(gas)) out[k] = { min: Math.min(...v), max: Math.max(...v), avg: Math.round(v.reduce((a, b) => a + b, 0) / v.length), n: v.length };
  fs.mkdirSync(path.join(__dirname, "..", "gas"), { recursive: true });
  fs.writeFileSync(path.join(__dirname, "..", "gas", `${label}.json`), JSON.stringify(out, null, 2));
  console.table(out);
}
main().catch((e) => { console.error(e); process.exit(1); });
