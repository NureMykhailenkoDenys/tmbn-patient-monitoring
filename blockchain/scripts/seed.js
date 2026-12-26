// Наповнення системи демонстраційними даними: лікарі, чергові, пристрої, версія моделі, згода.
const { ethers } = require("hardhat");
const { contracts, signers, send, save } = require("./common");

async function main() {
  const { registry, careLog, alerts, d } = await contracts();
  const s = await signers();
  const DOCTOR = await registry.DOCTOR_ROLE();
  for (const [name, who] of [["лікар", s.doctor], ["черговий 1", s.duty1], ["черговий 2", s.duty2]]) {
    if (!(await registry.hasRole(DOCTOR, who.address))) await send(`DOCTOR_ROLE: ${name}`, registry.grantRole(DOCTOR, who.address));
  }
  for (const [name, who] of [["черговий 1", s.duty1], ["черговий 2", s.duty2]]) {
    if (!(await registry.hasRole(await registry.DUTY_ROLE(), who.address))) await send(`addDutyDoctor: ${name}`, registry.addDutyDoctor(who.address));
  }
  const device = ethers.id("ECG-PATCH-0001");
  const [p] = await registry.deviceInfo(device);
  if (p === ethers.ZeroAddress) await send("registerDevice", registry.registerDevice(device, s.patient.address));
  if ((await registry.doctorOf(s.patient.address)) !== s.doctor.address) await send("assignDoctor", registry.assignDoctor(s.patient.address, s.doctor.address));
  const model = process.env.MODEL_HASH || ethers.sha256(ethers.toUtf8Bytes("stub-model-v0"));
  if ((await alerts.getModel(model)).registeredAt === 0n) await send("registerModel", alerts.registerModel(model, process.env.MODEL_NAME || "stub-v0"));
  if (!(await careLog.hasAccess(s.patient.address, s.doctor.address))) await send("grantConsent (пацієнт)", careLog.connect(s.patient).grantConsent(s.doctor.address));
  save({ ...d, device, patient: s.patient.address, doctor: s.doctor.address, duty: [s.duty1.address, s.duty2.address], model });
  console.log("Готово: пристрій", device, "модель", model);
}
main().catch((e) => { console.error(e); process.exit(1); });
