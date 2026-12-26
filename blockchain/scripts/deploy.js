// Розгортання трьох контрактів і налаштування ролей між ними.
// npx hardhat run scripts/deploy.js --network localhost|sepolia
const { ethers, network } = require("hardhat");
const { save, signers, send } = require("./common");

async function main() {
  const { admin, oracle } = await signers();
  const ack = Number(process.env.ACK_TIMEOUT || 60);
  const esc = Number(process.env.ESC_TIMEOUT || 120);
  console.log(`Мережа ${network.name}, адміністратор ${admin.address}`);

  const registry = await ethers.deployContract("DeviceRegistry", [admin.address]);
  await registry.waitForDeployment();
  const careLog = await ethers.deployContract("CareLog", [admin.address]);
  await careLog.waitForDeployment();
  const alerts = await ethers.deployContract("AlertManager", [
    admin.address, await registry.getAddress(), await careLog.getAddress(), ack, esc,
  ]);
  await alerts.waitForDeployment();

  await send("CareLog: роль контракту тривог", careLog.grantRole(await careLog.ALERT_MANAGER_ROLE(), await alerts.getAddress()));
  await send("CareLog: роль оракула", careLog.grantRole(await careLog.ORACLE_ROLE(), oracle.address));
  await send("AlertManager: роль оракула", alerts.grantRole(await alerts.ORACLE_ROLE(), oracle.address));

  const d = {
    network: network.name,
    chainId: Number((await ethers.provider.getNetwork()).chainId),
    DeviceRegistry: await registry.getAddress(),
    CareLog: await careLog.getAddress(),
    AlertManager: await alerts.getAddress(),
    admin: admin.address,
    oracle: oracle.address,
    ackTimeout: ack,
    escalationTimeout: esc,
    deployedAt: new Date().toISOString(),
    fromBlock: (await registry.deploymentTransaction().wait()).blockNumber,
  };
  save(d);
  console.table(d);
}
main().catch((e) => { console.error(e); process.exit(1); });
