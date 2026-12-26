// Жоден черговий не відповів: три ескалації, далі адміністратор призначає лікаря вручну (reassign).
// npx hardhat run scripts/reassign.js --network localhost|sepolia   (у Sepolia чекає справжніх дедлайнів, ~8 хв)
const { ethers, network } = require("hardhat");
const { contracts, signers, send, settled } = require("./common");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitPast(deadline) {
  if (network.name !== "sepolia") {
    await network.provider.send("evm_setNextBlockTimestamp", [Number(deadline) + 1]);
    await network.provider.send("evm_mine");
    return;
  }
  // запас у два слоти: сусідній вузол може відставати, і оцінка газу дала б DeadlineNotReached
  while (BigInt((await ethers.provider.getBlock("latest")).timestamp) <= deadline + 24n) await sleep(6000);
}

async function main() {
  const { careLog, alerts, d } = await contracts();
  const s = await signers();
  const input = ethers.sha256(ethers.toUtf8Bytes(`reassign-${Date.now()}`));
  await send("storeRecord (оракул)", careLog.connect(s.oracle).storeRecord(input, d.patient));
  await settled(() => careLog.recordPatient(input), (p) => p === d.patient);
  await send("raiseAlert (оракул)", alerts.connect(s.oracle).raiseAlert(d.device, 9100, 2, d.model, input));
  const id = await settled(() => alerts.alertByInput(input), (x) => x > 0n);
  let a = await settled(() => alerts.getAlert(id));
  console.log(`Тривога #${id}: відповідальний ${a.responder}`);
  for (let k = 1n; k <= 3n; k++) {
    await waitPast(a.deadline);
    await send(`escalate №${k}`, alerts.connect(s.keeper).escalate(id));
    a = await settled(() => alerts.getAlert(id), (x) => x.escalations === k);
    console.log(`   відповідальний ${a.responder}`);
  }
  await waitPast(a.deadline);
  await sleep(network.name === "sepolia" ? 15000 : 0);
  await alerts.connect(s.keeper).escalate.staticCall(id).then(
    () => console.log("четверта ескалація пройшла – помилка"),
    (e) => console.log(`escalate №4 відхилено: ${/custom error '(\w+)/.exec(e.message)?.[1] || (e.data && alerts.interface.parseError(e.data)?.name) || e.message}`));
  await send("reassign (адміністратор)", alerts.reassign(id, s.doctor.address));
  await settled(() => alerts.getAlert(id), (x) => x.responder === s.doctor.address);
  await send("acknowledge (лікар)", alerts.connect(s.doctor).acknowledge(id));
  await settled(() => alerts.getAlert(id), (x) => x.state === 2n);
  await send("resolve (лікар)", alerts.connect(s.doctor).resolve(id, true, ethers.id("Переглянуто після ручного призначення")));
  a = await settled(() => alerts.getAlert(id), (x) => x.state === 4n);
  console.log(`Стан: Resolved, ескалацій ${a.escalations}, записів у журналі ${(await careLog.reactionsOf(id)).length}`);
}
main().catch((e) => { console.error(e); process.exit(1); });
