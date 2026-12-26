// Головний сценарій теми: оракул створює тривогу, лікар мовчить, ескалація, черговий закриває.
// Оракул тут – заглушка: тестовий результат і хеш реального 10-секундного вікна ЕКГ.
const fs = require("fs");
const path = require("path");
const { ethers, network } = require("hardhat");
const { contracts, signers, send, settled } = require("./common");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitPast(deadline) {
  if (network.name === "hardhat" || network.name === "localhost") {
    await network.provider.send("evm_setNextBlockTimestamp", [Number(deadline) + 1]);
    await network.provider.send("evm_mine");
    return;
  }
  for (;;) {
    const b = await ethers.provider.getBlock("latest");
    if (BigInt(b.timestamp) > deadline + 12n) return;   // запас в один слот для відсталих вузлів
    console.log(`  очікування дедлайну: ще ${Number(deadline) + 12 - b.timestamp} с`);
    await sleep(12000);
  }
}

async function main() {
  const { registry, careLog, alerts, d } = await contracts();
  const s = await signers();
  const file = process.env.ECG_FILE || path.join(__dirname, "..", "..", "data", "samples", "window_208_0.json");
  const bytes = fs.readFileSync(file);
  const input = ethers.sha256(bytes);
  console.log(`Вікно ЕКГ ${path.basename(file)}, SHA-256 ${input}`);
  const t0 = Date.now();

  if ((await careLog.recordPatient(input)) === ethers.ZeroAddress) {
    await send("1. storeRecord (оракул)", careLog.connect(s.oracle).storeRecord(input, d.patient));
    await settled(() => careLog.recordPatient(input), (p) => p === d.patient);
  }
  let id = await alerts.alertByInput(input);
  if (id === 0n) {
    await send("2. raiseAlert (оракул)", alerts.connect(s.oracle).raiseAlert(d.device, 9300, 2, d.model, input));
    id = await settled(() => alerts.alertByInput(input), (x) => x > 0n);
  }
  let a = await settled(() => alerts.getAlert(id));
  console.log(`Тривога #${id}: відповідальний ${a.responder}, дедлайн ${a.deadline}`);

  let dutyAddr = a.responder;
  if (a.state === 1n) {
    console.log("3. Лікар не реагує...");
    await waitPast(a.deadline);
    const r = await send("4. escalate (будь-хто)", alerts.connect(s.keeper).escalate(id));
    // відповідального беремо з події: публічний RPC може ще віддавати старий стан
    dutyAddr = r.logs.map((l) => { try { return alerts.interface.parseLog(l); } catch { return null; } })
      .find((e) => e && e.name === "AlertEscalated").args.to;
  }
  const duty = [s.duty1, s.duty2].find((x) => x.address === dutyAddr);
  console.log(`   черговий: ${duty.address}`);
  a = await settled(() => alerts.getAlert(id), (x) => x.responder === dutyAddr);
  if (a.state !== 2n && a.state < 4n) await send("5. acknowledge (черговий)", alerts.connect(duty).acknowledge(id));
  await settled(() => alerts.getAlert(id), (x) => x.state >= 2n && x.state !== 3n);
  await send("6. accessRecord (черговий)", careLog.connect(duty).accessRecord(input));
  await send("7. resolve (черговий)", alerts.connect(duty).resolve(id, true, ethers.id("Підтверджено: шлуночкова екстрасистолія")));
  a = await settled(() => alerts.getAlert(id), (x) => x.state >= 4n);
  const states = ["None", "Raised", "Acknowledged", "Escalated", "Resolved", "FalseAlarm"];
  console.log(`Стан тривоги: ${states[Number(a.state)]}, ескалацій: ${a.escalations}`);
  const log = await settled(() => careLog.reactionsOf(id), (x) => x.some((y) => y.action >= 4n));
  console.log("Журнал реакцій:", log.map((x) => `${["", "призначено", "підтверджено", "ескалація", "закрито", "хибна"][Number(x.action)]}@${x.timestamp}`).join(", "));
  console.log(`Сценарій пройдено за ${((Date.now() - t0) / 1000).toFixed(0)} с`);
}
main().catch((e) => { console.error(e); process.exit(1); });
