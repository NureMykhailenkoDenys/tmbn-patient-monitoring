const { ethers } = require("hardhat");

const ACK = 120;      // секунд на підтвердження тривоги
const ESC = 180;      // секунд на розгляд після ескалації

const id = (s) => ethers.id(s);                       // keccak256 від рядка
const h = (s) => ethers.sha256(ethers.toUtf8Bytes(s)); // SHA-256, як у сервісі

/// Розгортає три контракти, налаштовує ролі й заповнює тестовими даними
async function deployFixture() {
  const [admin, oracle, doctor, duty1, duty2, patient, stranger] = await ethers.getSigners();

  const registry = await ethers.deployContract("DeviceRegistry", [admin.address]);
  const careLog = await ethers.deployContract("CareLog", [admin.address]);
  const alerts = await ethers.deployContract("AlertManager", [
    admin.address, await registry.getAddress(), await careLog.getAddress(), ACK, ESC,
  ]);

  const DOCTOR = await registry.DOCTOR_ROLE();
  await registry.grantRole(DOCTOR, doctor.address);
  await registry.grantRole(DOCTOR, duty1.address);
  await registry.grantRole(DOCTOR, duty2.address);
  await registry.addDutyDoctor(duty1.address);
  await registry.addDutyDoctor(duty2.address);
  await careLog.grantRole(await careLog.ORACLE_ROLE(), oracle.address);
  await careLog.grantRole(await careLog.ALERT_MANAGER_ROLE(), await alerts.getAddress());
  await alerts.grantRole(await alerts.ORACLE_ROLE(), oracle.address);

  const device = id("ECG-PATCH-0001");
  await registry.registerDevice(device, patient.address);
  await registry.assignDoctor(patient.address, doctor.address);

  const model = h("model-v1");
  await alerts.registerModel(model, "xgb-v1");

  return { registry, careLog, alerts, admin, oracle, doctor, duty1, duty2, patient, stranger, device, model };
}

/// Оракул зберігає запис і створює тривогу; повертає id тривоги та хеш вхідних даних
async function raise(ctx, tag = "window-1", score = 9100, label = 2) {
  const input = h(tag);
  await ctx.careLog.connect(ctx.oracle).storeRecord(input, ctx.patient.address);
  await ctx.alerts.connect(ctx.oracle).raiseAlert(ctx.device, score, label, ctx.model, input);
  return { alertId: await ctx.alerts.alertCount(), input };
}

module.exports = { deployFixture, raise, ACK, ESC, id, h };
