const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");

const E = (x) => ethers.parseEther(String(x));
const DAY = 86400;
const S = { Active: 0n, Successful: 1n, Failed: 2n, Withdrawn: 3n };

async function deploy() {
  const [admin, verifier, creator, backer1, backer2, stranger] = await ethers.getSigners();
  const registry = await ethers.deployContract("CreatorRegistry", [admin.address]);
  const token = await ethers.deployContract("RewardToken", [admin.address]);
  const crowd = await ethers.deployContract("Crowdfunding", [admin.address, await registry.getAddress(), await token.getAddress()]);
  await token.grantRole(await token.MINTER_ROLE(), await crowd.getAddress());
  await registry.grantRole(await registry.VERIFIER_ROLE(), verifier.address);
  await registry.connect(creator).applyAsCreator("Studio Kharkiv");
  await registry.connect(verifier).approve(creator.address);
  await crowd.connect(creator).create(E(10), 7 * DAY, "Генератор для лікарні");
  const c = await crowd.getCampaign(0);
  return { registry, token, crowd, admin, verifier, creator, backer1, backer2, stranger, deadline: Number(c.deadline) };
}

async function successful() {
  const f = await deploy();
  await f.crowd.connect(f.backer1).contribute(0, { value: E(6) });
  await f.crowd.connect(f.backer2).contribute(0, { value: E(4) });
  await time.increaseTo(f.deadline + 1);
  return f;
}

async function failed() {
  const f = await deploy();
  await f.crowd.connect(f.backer1).contribute(0, { value: E(3) });
  await f.crowd.connect(f.backer2).contribute(0, { value: E(2) });
  await time.increaseTo(f.deadline + 1);
  return f;
}

describe("CreatorRegistry", () => {
  it("заявка і схвалення автора з подіями", async () => {
    const { registry, stranger, verifier } = await loadFixture(deploy);
    await expect(registry.connect(stranger).applyAsCreator("Новий автор")).to.emit(registry, "CreatorApplied").withArgs(stranger.address, "Новий автор");
    expect(await registry.isCreator(stranger.address)).to.equal(false);
    await expect(registry.connect(verifier).approve(stranger.address)).to.emit(registry, "CreatorApproved").withArgs(stranger.address, verifier.address);
    expect(await registry.isCreator(stranger.address)).to.equal(true);
  });
  it("відхиляє порожнє ім'я і повторну заявку", async () => {
    const { registry, creator, stranger } = await loadFixture(deploy);
    await expect(registry.connect(stranger).applyAsCreator("")).to.be.revertedWithCustomError(registry, "EmptyName");
    await expect(registry.connect(creator).applyAsCreator("ще раз")).to.be.revertedWithCustomError(registry, "AlreadyApplied");
  });
  it("схвалювати може лише верифікатор і лише заявку в очікуванні", async () => {
    const { registry, stranger, creator, verifier } = await loadFixture(deploy);
    await registry.connect(stranger).applyAsCreator("X");
    await expect(registry.connect(stranger).approve(stranger.address)).to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount");
    await expect(registry.connect(verifier).approve(creator.address)).to.be.revertedWithCustomError(registry, "NotPending");
  });
  it("блокування автора забороняє нові кампанії", async () => {
    const { registry, crowd, creator, verifier, stranger } = await loadFixture(deploy);
    await expect(registry.connect(verifier).ban(stranger.address)).to.be.revertedWithCustomError(registry, "UnknownCreator");
    await expect(registry.connect(verifier).ban(creator.address)).to.emit(registry, "CreatorBanned");
    await expect(crowd.connect(creator).create(E(1), DAY, "t")).to.be.revertedWithCustomError(crowd, "NotCreator");
  });
  it("повертає авторів частинами", async () => {
    const { registry, creator, stranger } = await loadFixture(deploy);
    await registry.connect(stranger).applyAsCreator("B");
    expect(await registry.creators(0, 10)).to.deep.equal([creator.address, stranger.address]);
    expect(await registry.creators(1, 1)).to.deep.equal([stranger.address]);
    expect(await registry.creators(5, 1)).to.deep.equal([]);
    expect((await registry.creatorOf(creator.address)).status).to.equal(2n);
  });
});

describe("RewardToken", () => {
  it("випускати токени може лише контракт кампаній", async () => {
    const { token, stranger } = await loadFixture(deploy);
    await expect(token.connect(stranger).mint(stranger.address, 1)).to.be.revertedWithCustomError(token, "AccessControlUnauthorizedAccount");
    expect(await token.symbol()).to.equal("BKR");
  });
});

describe("Crowdfunding: створення і внески", () => {
  it("створює кампанію з подією та даними", async () => {
    const { crowd, creator } = await loadFixture(deploy);
    await expect(crowd.connect(creator).create(E(5), DAY, "Друга")).to.emit(crowd, "CampaignCreated");
    const c = await crowd.getCampaign(1);
    expect(c.goal).to.equal(E(5));
    const [ev] = await crowd.queryFilter(crowd.filters.CampaignCreated(1));
    expect(ev.args.title).to.equal("Друга");
    expect(await crowd.campaignCount()).to.equal(2n);
  });
  it("не дозволяє створювати кампанію не-автору", async () => {
    const { crowd, stranger } = await loadFixture(deploy);
    await expect(crowd.connect(stranger).create(E(1), DAY, "x")).to.be.revertedWithCustomError(crowd, "NotCreator").withArgs(stranger.address);
  });
  it("перевіряє ціль і тривалість на межах", async () => {
    const { crowd, creator } = await loadFixture(deploy);
    await expect(crowd.connect(creator).create(0, DAY, "x")).to.be.revertedWithCustomError(crowd, "InvalidGoal");
    await expect(crowd.connect(creator).create(E(1), 3599, "x")).to.be.revertedWithCustomError(crowd, "InvalidDuration").withArgs(3599);
    await expect(crowd.connect(creator).create(E(1), 90 * DAY + 1, "x")).to.be.revertedWithCustomError(crowd, "InvalidDuration");
    await expect(crowd.connect(creator).create(E(1), 3600, "min")).to.emit(crowd, "CampaignCreated");
    await expect(crowd.connect(creator).create(E(1), 90 * DAY, "max")).to.emit(crowd, "CampaignCreated");
  });
  it("приймає внески і генерує Contributed", async () => {
    const { crowd, backer1 } = await loadFixture(deploy);
    await expect(crowd.connect(backer1).contribute(0, { value: E(1) })).to.emit(crowd, "Contributed").withArgs(0, backer1.address, E(1));
    await crowd.connect(backer1).contribute(0, { value: E(2) });
    expect(await crowd.contributionOf(0, backer1.address)).to.equal(E(3));
    expect((await crowd.getCampaign(0)).raised).to.equal(E(3));
  });
  it("відхиляє нульовий внесок і невідому кампанію", async () => {
    const { crowd, backer1 } = await loadFixture(deploy);
    await expect(crowd.connect(backer1).contribute(0, { value: 0 })).to.be.revertedWithCustomError(crowd, "ZeroAmount");
    await expect(crowd.connect(backer1).contribute(7, { value: 1 })).to.be.revertedWithCustomError(crowd, "UnknownCampaign").withArgs(7);
  });
  it("внесок в останню секунду приймається, через секунду після дедлайну – ні", async () => {
    const { crowd, backer1, deadline } = await loadFixture(deploy);
    await time.setNextBlockTimestamp(deadline);
    await expect(crowd.connect(backer1).contribute(0, { value: 1 })).to.emit(crowd, "Contributed");
    await time.setNextBlockTimestamp(deadline + 1);
    await expect(crowd.connect(backer1).contribute(0, { value: 1 })).to.be.revertedWithCustomError(crowd, "WrongState").withArgs(0, S.Failed);
  });
});

describe("Crowdfunding: успішна кампанія", () => {
  it("після дедлайну з досягнутою ціллю стан Successful", async () => {
    const { crowd } = await loadFixture(successful);
    expect(await crowd.stateOf(0)).to.equal(S.Successful);
  });
  it("до дедлайну автор кошти не забирає", async () => {
    const { crowd, creator, backer1 } = await loadFixture(deploy);
    await crowd.connect(backer1).contribute(0, { value: E(20) });
    await expect(crowd.connect(creator).withdraw(0)).to.be.revertedWithCustomError(crowd, "WrongState").withArgs(0, S.Active);
  });
  it("автор забирає кошти мінус 2 % комісії, один раз", async () => {
    const { crowd, creator } = await loadFixture(successful);
    await expect(crowd.connect(creator).withdraw(0)).to.changeEtherBalances([creator, crowd], [E(9.8), -E(9.8)]);
    expect(await crowd.feesAccrued()).to.equal(E(0.2));
    expect(await crowd.stateOf(0)).to.equal(S.Withdrawn);
    await expect(crowd.connect(creator).withdraw(0)).to.be.revertedWithCustomError(crowd, "WrongState").withArgs(0, S.Withdrawn);
  });
  it("забирати кошти може лише автор кампанії", async () => {
    const { crowd, backer1 } = await loadFixture(successful);
    await expect(crowd.connect(backer1).withdraw(0)).to.be.revertedWithCustomError(crowd, "NotCampaignCreator");
  });
  it("Withdrawn подія з сумою і комісією", async () => {
    const { crowd, creator } = await loadFixture(successful);
    await expect(crowd.connect(creator).withdraw(0)).to.emit(crowd, "Withdrawn").withArgs(0, creator.address, E(9.8), E(0.2));
  });
  it("вкладники отримують 100 BKR за 1 ETH, один раз", async () => {
    const { crowd, token, backer1 } = await loadFixture(successful);
    await expect(crowd.connect(backer1).claimReward(0)).to.emit(crowd, "RewardClaimed").withArgs(0, backer1.address, E(600));
    expect(await token.balanceOf(backer1.address)).to.equal(E(600));
    await expect(crowd.connect(backer1).claimReward(0)).to.be.revertedWithCustomError(crowd, "AlreadyClaimed");
  });
  it("винагорода доступна і після виплати автору, але не тим, хто не вкладав", async () => {
    const { crowd, creator, backer2, stranger } = await loadFixture(successful);
    await crowd.connect(creator).withdraw(0);
    await expect(crowd.connect(backer2).claimReward(0)).to.emit(crowd, "RewardClaimed");
    await expect(crowd.connect(stranger).claimReward(0)).to.be.revertedWithCustomError(crowd, "NothingToRefund");
  });
  it("повернення коштів з успішної кампанії неможливе", async () => {
    const { crowd, backer1 } = await loadFixture(successful);
    await expect(crowd.connect(backer1).refund(0)).to.be.revertedWithCustomError(crowd, "WrongState").withArgs(0, S.Successful);
  });
  it("адміністратор забирає комісію платформи", async () => {
    const { crowd, creator, admin, stranger } = await loadFixture(successful);
    await expect(crowd.withdrawFees(admin.address)).to.be.revertedWithCustomError(crowd, "ZeroAmount");
    await crowd.connect(creator).withdraw(0);
    await expect(crowd.connect(stranger).withdrawFees(stranger.address)).to.be.revertedWithCustomError(crowd, "AccessControlUnauthorizedAccount");
    await expect(crowd.withdrawFees(admin.address)).to.changeEtherBalance(admin, E(0.2));
    expect(await crowd.feesAccrued()).to.equal(0n);
  });
});

describe("Crowdfunding: провальна кампанія", () => {
  it("кожен вкладник сам повертає свій внесок", async () => {
    const { crowd, backer1, backer2 } = await loadFixture(failed);
    expect(await crowd.stateOf(0)).to.equal(S.Failed);
    await expect(crowd.connect(backer1).refund(0)).to.changeEtherBalance(backer1, E(3));
    await expect(crowd.connect(backer2).refund(0)).to.emit(crowd, "Refunded").withArgs(0, backer2.address, E(2));
  });
  it("повторне повернення і повернення без внеску відхиляються", async () => {
    const { crowd, backer1, stranger } = await loadFixture(failed);
    await crowd.connect(backer1).refund(0);
    await expect(crowd.connect(backer1).refund(0)).to.be.revertedWithCustomError(crowd, "NothingToRefund");
    await expect(crowd.connect(stranger).refund(0)).to.be.revertedWithCustomError(crowd, "NothingToRefund");
  });
  it("до дедлайну повернення неможливе, автор провальної кампанії нічого не отримує", async () => {
    const { crowd, creator, backer1 } = await loadFixture(deploy);
    await crowd.connect(backer1).contribute(0, { value: E(1) });
    await expect(crowd.connect(backer1).refund(0)).to.be.revertedWithCustomError(crowd, "WrongState").withArgs(0, S.Active);
    await time.increase(8 * DAY);
    await expect(crowd.connect(creator).withdraw(0)).to.be.revertedWithCustomError(crowd, "WrongState").withArgs(0, S.Failed);
    await expect(crowd.connect(backer1).claimReward(0)).to.be.revertedWithCustomError(crowd, "WrongState");
  });
  it("рівно в ціль – кампанія успішна (гранична сума)", async () => {
    const { crowd, backer1 } = await loadFixture(deploy);
    await crowd.connect(backer1).contribute(0, { value: E(10) });
    await time.increase(7 * DAY + 1);
    expect(await crowd.stateOf(0)).to.equal(S.Successful);
  });
});

describe("Crowdfunding: аварійна зупинка і читання", () => {
  it("пауза блокує створення, внески, виплату і винагороду, але не повернення коштів", async () => {
    const f = await loadFixture(failed);
    await expect(f.crowd.connect(f.stranger).pause()).to.be.revertedWithCustomError(f.crowd, "AccessControlUnauthorizedAccount");
    await f.crowd.pause();
    await expect(f.crowd.connect(f.creator).create(E(1), DAY, "x")).to.be.revertedWithCustomError(f.crowd, "EnforcedPause");
    await expect(f.crowd.connect(f.backer1).refund(0)).to.emit(f.crowd, "Refunded");
    await f.crowd.unpause();
    await expect(f.crowd.connect(f.creator).create(E(1), DAY, "x")).to.emit(f.crowd, "CampaignCreated");
  });
  it("пауза блокує внески і виплату автору", async () => {
    const f = await loadFixture(successful);
    await f.crowd.pause();
    await expect(f.crowd.connect(f.creator).withdraw(0)).to.be.revertedWithCustomError(f.crowd, "EnforcedPause");
    await expect(f.crowd.connect(f.backer1).claimReward(0)).to.be.revertedWithCustomError(f.crowd, "EnforcedPause");
    await expect(f.crowd.connect(f.backer1).contribute(0, { value: 1 })).to.be.revertedWithCustomError(f.crowd, "EnforcedPause");
  });
  it("кампанії читаються частинами", async () => {
    const { crowd, creator } = await loadFixture(deploy);
    for (let i = 0; i < 4; i++) await crowd.connect(creator).create(E(i + 1), DAY, `c${i}`);
    expect((await crowd.getCampaigns(0, 2)).length).to.equal(2);
    expect((await crowd.getCampaigns(3, 10)).map((c) => c.goal)).to.deep.equal([E(3), E(4)]);
    expect((await crowd.getCampaigns(9, 1)).length).to.equal(0);
    await expect(crowd.stateOf(9)).to.be.revertedWithCustomError(crowd, "UnknownCampaign");
  });
  it("якщо отримувач відхиляє платіж, транзакція відкочується і внесок зберігається", async () => {
    const { crowd } = await loadFixture(deploy);
    const rej = await ethers.deployContract("RejectingBacker");
    await rej.contribute(await crowd.getAddress(), 0, { value: E(1) });
    await time.increase(8 * DAY);
    await expect(rej.refund(await crowd.getAddress(), 0)).to.be.revertedWithCustomError(crowd, "TransferFailed");
    expect(await crowd.contributionOf(0, await rej.getAddress())).to.equal(E(1));
  });
});

describe("Атака повторного входу на refund", () => {
  async function vulnerable() {
    const [, b1, b2, evil] = await ethers.getSigners();
    const v = await ethers.deployContract("VulnerableCrowdfunding", [E(100), DAY]);
    await v.connect(b1).contribute({ value: E(5) });
    await v.connect(b2).contribute({ value: E(4) });
    const atk = await ethers.deployContract("RefundAttacker", [await v.getAddress(), false], evil);
    await atk.connect(evil).deposit(0, { value: E(1) });
    await time.increase(DAY + 1);
    return { v, atk, evil };
  }

  it("вразлива версія: атакувальник з внеском 1 ETH викрадає всі 10 ETH", async () => {
    const { v, atk } = await loadFixture(vulnerable);
    await atk.attack();
    expect(await ethers.provider.getBalance(await v.getAddress())).to.equal(0n);
    expect(await ethers.provider.getBalance(await atk.getAddress())).to.equal(E(10));
    expect(await atk.reentries()).to.equal(9n);
  });

  it("виправлена версія: та сама атака провалюється, кошти інших вкладників на місці", async () => {
    const f = await loadFixture(failed);
    const atk = await ethers.deployContract("RefundAttacker", [await f.crowd.getAddress(), true]);
    // атакувальник вклав до дедлайну у нову кампанію
    await f.crowd.connect(f.creator).create(E(100), DAY, "ціль");
    await atk.deposit(1, { value: E(1) });
    await f.crowd.connect(f.backer1).contribute(1, { value: E(5) });
    await time.increase(DAY + 1);
    const before = await ethers.provider.getBalance(await f.crowd.getAddress());
    await expect(atk.attack()).to.be.revertedWithCustomError(f.crowd, "TransferFailed");
    expect(await ethers.provider.getBalance(await f.crowd.getAddress())).to.equal(before);
    expect(await f.crowd.contributionOf(1, f.backer1.address)).to.equal(E(5));
  });
});
