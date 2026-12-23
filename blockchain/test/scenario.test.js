const { expect } = require("chai");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");
const { deployFixture, raise, ACK, h } = require("./fixture");

describe("Інтеграція трьох контрактів", () => {
  it("головний сценарій: тривога, мовчання лікаря, ескалація, закриття черговим", async () => {
    const ctx = await loadFixture(deployFixture);
    const { alertId, input } = await raise(ctx);
    let a = await ctx.alerts.getAlert(alertId);
    expect(a.state).to.equal(1n);
    expect(a.responder).to.equal(ctx.doctor.address);

    await time.increase(ACK + 1);
    await expect(ctx.alerts.connect(ctx.stranger).escalate(alertId)).to.emit(ctx.alerts, "AlertEscalated");
    a = await ctx.alerts.getAlert(alertId);
    const duty = [ctx.duty1, ctx.duty2].find((d) => d.address === a.responder);

    await ctx.alerts.connect(duty).acknowledge(alertId);
    // черговий бачить дані без згоди пацієнта – екстрений доступ
    await expect(ctx.careLog.connect(duty).accessRecord(input))
      .to.emit(ctx.careLog, "AccessLogged").withArgs(input, duty.address, ctx.patient.address, true);
    await ctx.alerts.connect(duty).resolve(alertId, true, h("note"));
    expect((await ctx.alerts.getAlert(alertId)).state).to.equal(4n);

    const log = await ctx.careLog.reactionsOf(alertId);
    expect(log.map((x) => Number(x.action))).to.deep.equal([3, 2, 4]);
    expect(log.every((x) => x.by === duty.address)).to.equal(true);
  });

  it("негативний сценарій: закріплений лікар запізнився і не може перехопити тривогу", async () => {
    const ctx = await loadFixture(deployFixture);
    const { alertId } = await raise(ctx);
    await time.increase(ACK + 1);
    await ctx.alerts.escalate(alertId);
    await expect(ctx.alerts.connect(ctx.doctor).acknowledge(alertId)).to.be.revertedWithCustomError(ctx.alerts, "NotResponder");
  });

  it("контракт тривог без ролі в CareLog не може записати реакцію", async () => {
    const ctx = await loadFixture(deployFixture);
    const { alertId } = await raise(ctx);
    await ctx.careLog.revokeRole(await ctx.careLog.ALERT_MANAGER_ROLE(), await ctx.alerts.getAddress());
    await expect(ctx.alerts.connect(ctx.doctor).acknowledge(alertId))
      .to.be.revertedWithCustomError(ctx.careLog, "AccessControlUnauthorizedAccount");
  });

  it("журнал реакцій відновлює хронологію з мітками часу блоків", async () => {
    const ctx = await loadFixture(deployFixture);
    const { alertId } = await raise(ctx);
    await ctx.alerts.connect(ctx.doctor).acknowledge(alertId);
    await time.increase(30);
    await ctx.alerts.connect(ctx.doctor).resolve(alertId, false, h("artifact"));
    const log = await ctx.careLog.reactionsOf(alertId);
    expect(log.map((x) => Number(x.action))).to.deep.equal([2, 5]);
    expect(log[1].timestamp - log[0].timestamp).to.be.gte(30n);
  });
});
