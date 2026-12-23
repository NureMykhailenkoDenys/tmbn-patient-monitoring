// Кілька кроків сценарію в Sepolia (для скріншотів оглядача блоків): заявка, схвалення, кампанія, внесок.
const fs = require("fs");
const path = require("path");
const { ethers } = require("hardhat");

async function main() {
  const [admin, creator, backer] = await ethers.getSigners();
  const d = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "deployments", "sepolia.json")));
  const reg = await ethers.getContractAt("CreatorRegistry", d.CreatorRegistry);
  const crowd = await ethers.getContractAt("Crowdfunding", d.Crowdfunding);
  const log = [];
  const step = async (name, p) => { const tx = await p; const r = await tx.wait(); const s = `${name.padEnd(28)} газ ${String(r.gasUsed).padStart(7)}  https://sepolia.etherscan.io/tx/${tx.hash}`; console.log(s); log.push(s); };
  await step("applyAsCreator (автор)", reg.connect(creator).applyAsCreator("Волонтерська група «Світло»"));
  await step("approve (адміністратор)", reg.connect(admin).approve(creator.address));
  await new Promise((r) => setTimeout(r, 15000));
  await step("create (автор)", crowd.connect(creator).create(ethers.parseEther("0.01"), 3600, "Генератор для лікарні", { gasLimit: 500000 }));
  await new Promise((r) => setTimeout(r, 15000));
  await step("contribute 0.004 ETH (вкладник)", crowd.connect(backer).contribute(0, { value: ethers.parseEther("0.004"), gasLimit: 300000 }));
  fs.writeFileSync(path.join(__dirname, "..", "results", "sepolia_demo.txt"), log.join("\n"));
}
main().catch((e) => { console.error(e); process.exit(1); });
