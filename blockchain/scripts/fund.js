// Поповнення акаунтів ролей тестовим ефіром з акаунта адміністратора (лише Sepolia).
const { ethers } = require("hardhat");
const { signers } = require("./common");

async function main() {
  const s = await signers();
  const plan = { oracle: "0.25", doctor: "0.05", duty1: "0.05", duty2: "0.05", patient: "0.03", keeper: "0.05" };
  for (const [role, amount] of Object.entries(plan)) {
    const to = s[role].address;
    const bal = await ethers.provider.getBalance(to);
    if (bal >= ethers.parseEther(amount) / 2n) { console.log(role, "вже має", ethers.formatEther(bal)); continue; }
    const tx = await s.admin.sendTransaction({ to, value: ethers.parseEther(amount) });
    await tx.wait();
    console.log(`${role.padEnd(8)} ${to} +${amount} ETH  ${tx.hash}`);
  }
  console.log("Залишок адміністратора:", ethers.formatEther(await ethers.provider.getBalance(s.admin.address)));
}
main().catch((e) => { console.error(e); process.exit(1); });
