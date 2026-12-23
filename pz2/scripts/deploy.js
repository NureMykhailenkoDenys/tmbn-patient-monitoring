// Розгортання трьох контрактів. Параметри – змінні середовища, ключі – лише з ../.env:
//   ADMIN (за замовчуванням – перший акаунт), VERIFIER (необов'язково)
// npx hardhat run scripts/deploy.js --network localhost|sepolia
const fs = require("fs");
const path = require("path");
const { ethers, network } = require("hardhat");

async function main() {
  const [deployer] = await ethers.getSigners();
  const admin = process.env.ADMIN || deployer.address;
  const registry = await ethers.deployContract("CreatorRegistry", [admin]);
  await registry.waitForDeployment();
  const token = await ethers.deployContract("RewardToken", [admin]);
  await token.waitForDeployment();
  const crowd = await ethers.deployContract("Crowdfunding", [admin, await registry.getAddress(), await token.getAddress()]);
  await crowd.waitForDeployment();
  await (await token.grantRole(await token.MINTER_ROLE(), await crowd.getAddress())).wait();
  if (process.env.VERIFIER) await (await registry.grantRole(await registry.VERIFIER_ROLE(), process.env.VERIFIER)).wait();
  const d = { network: network.name, chainId: Number((await ethers.provider.getNetwork()).chainId), admin,
              CreatorRegistry: await registry.getAddress(), RewardToken: await token.getAddress(), Crowdfunding: await crowd.getAddress(),
              fromBlock: (await registry.deploymentTransaction().wait()).blockNumber };
  fs.mkdirSync(path.join(__dirname, "..", "deployments"), { recursive: true });
  fs.writeFileSync(path.join(__dirname, "..", "deployments", `${network.name}.json`), JSON.stringify(d, null, 2));
  console.table(d);
}
main().catch((e) => { console.error(e); process.exit(1); });
