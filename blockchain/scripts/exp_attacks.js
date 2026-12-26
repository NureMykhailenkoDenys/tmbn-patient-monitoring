// Практична перевірка атак на контракти (ЛР 4). npx hardhat run scripts/exp_attacks.js
const fs = require("fs");
const path = require("path");
const { ethers } = require("hardhat");

async function attempt(name, target, fn) {
  try {
    const tx = await fn();
    await tx.wait();
    return { name, target, result: "УСПІШНА", detail: "транзакцію виконано" };
  } catch (e) {
    const m = /reverted with custom error '([^']+)'/.exec(e.message) || /reverted with reason string '([^']+)'/.exec(e.message);
    return { name, target, result: "відбита", detail: m ? m[1] : e.shortMessage || e.message.slice(0, 80) };
  }
}

async function main() {
  const [admin, oracle, doctor, duty1, duty2, patient, attacker, newOracle] = await ethers.getSigners();
  const reg = await ethers.deployContract("DeviceRegistry", [admin.address]);
  const care = await ethers.deployContract("CareLog", [admin.address]);
  const am = await ethers.deployContract("AlertManager", [admin.address, await reg.getAddress(), await care.getAddress(), 60, 60]);
  await reg.grantRole(await reg.DOCTOR_ROLE(), doctor.address);
  for (const d of [duty1, duty2]) { await reg.grantRole(await reg.DOCTOR_ROLE(), d.address); await reg.addDutyDoctor(d.address); }
  await care.grantRole(await care.ORACLE_ROLE(), oracle.address);
  await care.grantRole(await care.ALERT_MANAGER_ROLE(), await am.getAddress());
  await am.grantRole(await am.ORACLE_ROLE(), oracle.address);
  const dev = ethers.id("DEV"); await reg.registerDevice(dev, patient.address); await reg.assignDoctor(patient.address, doctor.address);
  const model = ethers.sha256(ethers.toUtf8Bytes("m")); await am.registerModel(model, "xgb");
  const h = (s) => ethers.sha256(ethers.toUtf8Bytes(s));
  await care.connect(oracle).storeRecord(h("w1"), patient.address);
  await am.connect(oracle).raiseAlert(dev, 9000, 2, model, h("w1"));
  const R = [];
  R.push(await attempt("Виклик функції оракула без ролі", "AlertManager.raiseAlert", () => am.connect(attacker).raiseAlert(dev, 9000, 2, model, h("w1x"))));
  R.push(await attempt("Підроблений запис у журнал реакцій", "CareLog.logReaction", () => care.connect(attacker).logReaction(1, attacker.address, 4)));
  R.push(await attempt("Повторна відправка результату (replay)", "AlertManager.raiseAlert", () => am.connect(oracle).raiseAlert(dev, 9000, 2, model, h("w1"))));
  R.push(await attempt("Зламаний оракул: тривога на неіснуючі дані", "AlertManager.raiseAlert", () => am.connect(oracle).raiseAlert(dev, 9900, 2, model, h("fake"))));
  R.push(await attempt("Зламаний оракул: рішення від незареєстрованої моделі", "AlertManager.raiseAlert", async () => { await care.connect(oracle).storeRecord(h("w2"), patient.address); return am.connect(oracle).raiseAlert(dev, 9900, 2, h("evil-model"), h("w2")); }));
  R.push(await attempt("Доступ до даних без згоди", "CareLog.accessRecord", () => care.connect(attacker).accessRecord(h("w1"))));
  R.push(await attempt("Передчасна ескалація (випередження лікаря)", "AlertManager.escalate", () => am.connect(attacker).escalate(1)));
  R.push(await attempt("Чужий лікар закриває тривогу", "AlertManager.resolve", async () => { await am.connect(doctor).acknowledge(1); return am.connect(duty1).resolve(1, false, ethers.ZeroHash); }));
  const tamper = await care.verifyRecord(h("w1 змінений"));
  R.push({ name: "Підміна файлу у сховищі", target: "CareLog.verifyRecord", result: tamper.exists ? "УСПІШНА" : "виявлена", detail: "хеш зміненого файлу не знайдено в ланцюгу" });
  // найближча до успіху: зламаний оракул з активною моделлю створює хибні тривоги на справжні дані
  let spam = 0;
  for (let i = 0; i < 5; i++) { await care.connect(oracle).storeRecord(h(`spam${i}`), patient.address); await am.connect(oracle).raiseAlert(dev, 9999, 2, model, h(`spam${i}`)); spam++; }
  await am.pause();
  const blocked = await attempt("— після pause()", "AlertManager.raiseAlert", async () => { await care.connect(oracle).storeRecord(h("spam9"), patient.address).catch(() => {}); return am.connect(oracle).raiseAlert(dev, 9999, 2, model, h("spam9")); });
  await am.unpause();
  await am.replaceOracle(oracle.address, newOracle.address);
  const replaced = await attempt("— після replaceOracle()", "AlertManager.raiseAlert", () => am.connect(oracle).raiseAlert(dev, 9999, 2, model, h("spam9")));
  const store = await attempt("— запис у CareLog старим ключем", "CareLog.storeRecord", () => care.connect(oracle).storeRecord(h("spam10"), patient.address));
  R.push({ name: "Зламаний оракул: хибні тривоги на справжні дані", target: "AlertManager.raiseAlert", result: "частково успішна",
           detail: `створено ${spam} хибних тривог до реакції адміністратора; після pause: ${blocked.detail}; після заміни ключа raiseAlert: ${replaced.detail}, storeRecord: ${store.detail}` });
  fs.writeFileSync(path.join(__dirname, "..", "..", "experiments", "results", "attacks.json"), JSON.stringify(R, null, 1));
  for (const x of R) console.log(`${x.result.padEnd(16)} ${x.name} -> ${x.detail}`);
}
main().catch((e) => { console.error(e); process.exit(1); });
