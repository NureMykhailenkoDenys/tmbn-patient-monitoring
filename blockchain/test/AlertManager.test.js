const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");
const { deployFixture, raise, ACK, ESC, id, h } = require("./fixture");

const S = { None: 0n, Raised: 1n, Acknowledged: 2n, Escalated: 3n, Resolved: 4n, FalseAlarm: 5n };

describe("AlertManager", () => {
  describe("розгортання і моделі", () => {
    it("конструктор перевіряє адреси і межі таймаутів", async () => {
      const { registry, careLog, admin } = await loadFixture(deployFixture);
      const F = await ethers.getContractFactory("AlertManager");
      const r = await registry.getAddress(), c = await careLog.getAddress();
      await expect(F.deploy(ethers.ZeroAddress, r, c, ACK, ESC)).to.be.revertedWithCustomError(F, "ZeroAddress");
      await expect(F.deploy(admin.address, ethers.ZeroAddress, c, ACK, ESC)).to.be.revertedWithCustomError(F, "ZeroAddress");
      await expect(F.deploy(admin.address, r, c, 10, ESC)).to.be.revertedWithCustomError(F, "InvalidTimeout").withArgs(10);
      await expect(F.deploy(admin.address, r, c, ACK, 2 * 86400)).to.be.revertedWithCustomError(F, "InvalidTimeout");
    });

    it("реєструє версію моделі один раз і лише адміністратором", async () => {
      const { alerts, stranger, model } = await loadFixture(deployFixture);
      await expect(alerts.registerModel(model, "dup")).to.be.revertedWithCustomError(alerts, "ModelExists");
      await expect(alerts.connect(stranger).registerModel(h("m2"), "m2"))
        .to.be.revertedWithCustomError(alerts, "AccessControlUnauthorizedAccount");
      await expect(alerts.registerModel(h("m2"), "cnn-v1")).to.emit(alerts, "ModelRegistered").withArgs(h("m2"), "cnn-v1");
      expect(await alerts.modelVersions()).to.deep.equal([model, h("m2")]);
      expect((await alerts.getModel(h("m2"))).name).to.equal("cnn-v1");
    });

    it("вимкнена модель більше не приймається", async () => {
      const ctx = await loadFixture(deployFixture);
      await expect(ctx.alerts.deactivateModel(ctx.model)).to.emit(ctx.alerts, "ModelDeactivated").withArgs(ctx.model);
      await expect(ctx.alerts.deactivateModel(ctx.model)).to.be.revertedWithCustomError(ctx.alerts, "UnknownModel");
      await expect(raise(ctx)).to.be.revertedWithCustomError(ctx.alerts, "UnknownModel");
    });
  });

  describe("raiseAlert (функція оракула)", () => {
    it("створює тривогу в стані Raised з результатом, версією і хешем", async () => {
      const ctx = await loadFixture(deployFixture);
      const input = h("w1");
      await ctx.careLog.connect(ctx.oracle).storeRecord(input, ctx.patient.address);
      const tx = ctx.alerts.connect(ctx.oracle).raiseAlert(ctx.device, 9100, 2, ctx.model, input);
      await expect(tx).to.emit(ctx.alerts, "AlertRaised");
      const a = await ctx.alerts.getAlert(1);
      expect(a.state).to.equal(S.Raised);
      expect(a.score).to.equal(9100n);
      expect(a.label).to.equal(2n);
      expect(a.modelVersion).to.equal(ctx.model);
      expect(a.inputHash).to.equal(input);
      expect(a.responder).to.equal(ctx.doctor.address);
      expect(a.deadline).to.equal(a.raisedAt + BigInt(ACK));
      expect(await ctx.alerts.alertByInput(input)).to.equal(1n);
    });

    it("відхиляє виклик без ролі оракула", async () => {
      const ctx = await loadFixture(deployFixture);
      await expect(ctx.alerts.connect(ctx.stranger).raiseAlert(ctx.device, 1, 1, ctx.model, h("x")))
        .to.be.revertedWithCustomError(ctx.alerts, "AccessControlUnauthorizedAccount");
    });

    it("перевіряє межі результату моделі", async () => {
      const ctx = await loadFixture(deployFixture);
      const o = ctx.alerts.connect(ctx.oracle);
      await expect(o.raiseAlert(ctx.device, 10001, 1, ctx.model, h("x"))).to.be.revertedWithCustomError(ctx.alerts, "InvalidScore");
      await expect(o.raiseAlert(ctx.device, 5000, 0, ctx.model, h("x"))).to.be.revertedWithCustomError(ctx.alerts, "InvalidLabel");
      await expect(o.raiseAlert(ctx.device, 5000, 4, ctx.model, h("x"))).to.be.revertedWithCustomError(ctx.alerts, "InvalidLabel");
    });

    it("не записує те саме рішення двічі (повторний виклик)", async () => {
      const ctx = await loadFixture(deployFixture);
      const { input } = await raise(ctx, "same");
      await expect(ctx.alerts.connect(ctx.oracle).raiseAlert(ctx.device, 9100, 2, ctx.model, input))
        .to.be.revertedWithCustomError(ctx.alerts, "DuplicateDecision").withArgs(input, 1);
    });

    it("вимагає збережений запис того самого пацієнта", async () => {
      const ctx = await loadFixture(deployFixture);
      const o = ctx.alerts.connect(ctx.oracle);
      await expect(o.raiseAlert(ctx.device, 9000, 2, ctx.model, h("not-stored")))
        .to.be.revertedWithCustomError(ctx.alerts, "UnknownRecord");
      await ctx.careLog.connect(ctx.oracle).storeRecord(h("foreign"), ctx.stranger.address);
      await expect(o.raiseAlert(ctx.device, 9000, 2, ctx.model, h("foreign")))
        .to.be.revertedWithCustomError(ctx.alerts, "UnknownRecord");
    });

    it("відхиляє невідомий і деактивований пристрій", async () => {
      const ctx = await loadFixture(deployFixture);
      const o = ctx.alerts.connect(ctx.oracle);
      await expect(o.raiseAlert(id("nope"), 9000, 2, ctx.model, h("a"))).to.be.revertedWithCustomError(ctx.alerts, "UnknownDevice");
      await ctx.registry.deactivateDevice(ctx.device);
      await expect(o.raiseAlert(ctx.device, 9000, 2, ctx.model, h("a"))).to.be.revertedWithCustomError(ctx.alerts, "DeviceInactive");
    });

    it("без закріпленого лікаря тривогу отримує черговий", async () => {
      const ctx = await loadFixture(deployFixture);
      const dev = id("ECG-PATCH-0009");
      await ctx.registry.registerDevice(dev, ctx.stranger.address);
      await ctx.careLog.connect(ctx.oracle).storeRecord(h("s1"), ctx.stranger.address);
      await ctx.alerts.connect(ctx.oracle).raiseAlert(dev, 8000, 1, ctx.model, h("s1"));
      const a = await ctx.alerts.getAlert(1);
      expect([ctx.duty1.address, ctx.duty2.address]).to.include(a.responder);
    });
  });

  describe("переходи стану", () => {
    it("відповідальний лікар підтверджує тривогу до дедлайну", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx);
      await expect(ctx.alerts.connect(ctx.doctor).acknowledge(alertId))
        .to.emit(ctx.alerts, "AlertAcknowledged").withArgs(alertId, ctx.doctor.address);
      expect((await ctx.alerts.getAlert(alertId)).state).to.equal(S.Acknowledged);
    });

    it("інший лікар не може підтвердити чужу тривогу", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx);
      await expect(ctx.alerts.connect(ctx.duty1).acknowledge(alertId))
        .to.be.revertedWithCustomError(ctx.alerts, "NotResponder").withArgs(alertId, ctx.duty1.address);
    });

    it("після дедлайну підтвердження відхиляється (прострочений дедлайн)", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx);
      await time.increase(ACK + 1);
      await expect(ctx.alerts.connect(ctx.doctor).acknowledge(alertId)).to.be.revertedWithCustomError(ctx.alerts, "DeadlinePassed");
    });

    it("ескалація до дедлайну неможлива, після – передає черговому", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx);
      await expect(ctx.alerts.escalate(alertId)).to.be.revertedWithCustomError(ctx.alerts, "DeadlineNotReached");
      await time.increase(ACK + 1);
      await expect(ctx.alerts.connect(ctx.stranger).escalate(alertId)).to.emit(ctx.alerts, "AlertEscalated");
      const a = await ctx.alerts.getAlert(alertId);
      expect(a.state).to.equal(S.Escalated);
      expect(a.escalations).to.equal(1n);
      expect(a.responder).to.not.equal(ctx.doctor.address);
      expect(await ctx.careLog.hasAccess(ctx.patient.address, a.responder)).to.equal(true);
    });

    it("повторна ескалація дозволена не більше трьох разів", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx);
      await time.increase(ACK + 1);
      for (let i = 0; i < 3; i++) {
        await ctx.alerts.escalate(alertId);
        await time.increase(ESC + 1);
      }
      expect((await ctx.alerts.getAlert(alertId)).escalations).to.equal(3n);
      await expect(ctx.alerts.escalate(alertId)).to.be.revertedWithCustomError(ctx.alerts, "EscalationLimit");
    });

    it("після вичерпаних ескалацій адміністратор призначає лікаря, і той закриває тривогу", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId, input } = await raise(ctx);
      await expect(ctx.alerts.reassign(alertId, ctx.doctor.address))
        .to.be.revertedWithCustomError(ctx.alerts, "InvalidTransition").withArgs(alertId, S.Raised, S.Escalated);
      await time.increase(ACK + 1);
      await ctx.alerts.escalate(alertId);
      await time.increase(ESC + 1);
      await expect(ctx.alerts.reassign(alertId, ctx.doctor.address))
        .to.be.revertedWithCustomError(ctx.alerts, "EscalationAvailable").withArgs(alertId);
      await ctx.alerts.escalate(alertId);
      await time.increase(ESC + 1);
      await ctx.alerts.escalate(alertId);
      await expect(ctx.alerts.reassign(alertId, ctx.doctor.address))
        .to.be.revertedWithCustomError(ctx.alerts, "DeadlineNotReached");
      await time.increase(ESC + 1);
      const last = (await ctx.alerts.getAlert(alertId)).responder;

      await expect(ctx.alerts.connect(ctx.stranger).reassign(alertId, ctx.doctor.address))
        .to.be.revertedWithCustomError(ctx.alerts, "AccessControlUnauthorizedAccount");
      await expect(ctx.alerts.reassign(alertId, ctx.stranger.address))
        .to.be.revertedWithCustomError(ctx.alerts, "NotADoctor").withArgs(ctx.stranger.address);
      await expect(ctx.alerts.reassign(999, ctx.doctor.address))
        .to.be.revertedWithCustomError(ctx.alerts, "UnknownAlert");

      const deadline = BigInt(await time.latest()) + 1n + BigInt(ESC);
      await expect(ctx.alerts.reassign(alertId, ctx.doctor.address))
        .to.emit(ctx.alerts, "AlertReassigned").withArgs(alertId, last, ctx.doctor.address, deadline);
      await expect(ctx.alerts.connect(ctx.doctor).acknowledge(alertId)).to.emit(ctx.alerts, "AlertAcknowledged");
      await ctx.careLog.connect(ctx.doctor).accessRecord(input);
      await expect(ctx.alerts.connect(ctx.doctor).resolve(alertId, true, h("n"))).to.emit(ctx.alerts, "AlertClosed");
      const actions = (await ctx.careLog.reactionsOf(alertId)).map((r) => Number(r.action));
      expect(actions).to.deep.equal([3, 3, 3, 1, 2, 4]);
    });

    it("призначення вручну можна повторити, якщо й цей лікар не відповів", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx);
      await time.increase(ACK + 1);
      for (let i = 0; i < 3; i++) {
        await ctx.alerts.escalate(alertId);
        await time.increase(ESC + 1);
      }
      await ctx.alerts.reassign(alertId, ctx.doctor.address);
      await time.increase(ESC + 1);
      await expect(ctx.alerts.connect(ctx.doctor).acknowledge(alertId)).to.be.revertedWithCustomError(ctx.alerts, "DeadlinePassed");
      await ctx.alerts.reassign(alertId, ctx.duty1.address);
      await expect(ctx.alerts.connect(ctx.duty1).acknowledge(alertId)).to.emit(ctx.alerts, "AlertAcknowledged");
    });

    it("закриття: підтверджена аномалія і хибна тривога", async () => {
      const ctx = await loadFixture(deployFixture);
      const a1 = (await raise(ctx, "r1")).alertId;
      const a2 = (await raise(ctx, "r2")).alertId;
      const d = ctx.alerts.connect(ctx.doctor);
      await d.acknowledge(a1);
      await d.acknowledge(a2);
      await expect(d.resolve(a1, true, h("n1"))).to.emit(ctx.alerts, "AlertClosed").withArgs(a1, ctx.doctor.address, S.Resolved, h("n1"));
      await expect(d.resolve(a2, false, h("n2"))).to.emit(ctx.alerts, "AlertClosed").withArgs(a2, ctx.doctor.address, S.FalseAlarm, h("n2"));
      expect((await ctx.alerts.getAlert(a1)).noteHash).to.equal(h("n1"));
      expect((await ctx.alerts.getAlert(a2)).state).to.equal(S.FalseAlarm);
    });

    it("недопустимі переходи відхиляються InvalidTransition", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx);
      const d = ctx.alerts.connect(ctx.doctor);
      await expect(d.resolve(alertId, true, ethers.ZeroHash))
        .to.be.revertedWithCustomError(ctx.alerts, "InvalidTransition").withArgs(alertId, S.Raised, S.Resolved);
      await d.acknowledge(alertId);
      await time.increase(ACK + 1);
      await expect(ctx.alerts.escalate(alertId))
        .to.be.revertedWithCustomError(ctx.alerts, "InvalidTransition").withArgs(alertId, S.Acknowledged, S.Escalated);
      await expect(d.acknowledge(alertId)).to.be.revertedWithCustomError(ctx.alerts, "InvalidTransition");
      await d.resolve(alertId, true, ethers.ZeroHash);
      await expect(d.resolve(alertId, false, ethers.ZeroHash)).to.be.revertedWithCustomError(ctx.alerts, "InvalidTransition");
    });

    it("закрити тривогу може лише відповідальний", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx);
      await ctx.alerts.connect(ctx.doctor).acknowledge(alertId);
      await expect(ctx.alerts.connect(ctx.stranger).resolve(alertId, true, ethers.ZeroHash))
        .to.be.revertedWithCustomError(ctx.alerts, "NotResponder");
    });

    it("неіснуюча тривога – UnknownAlert", async () => {
      const { alerts } = await loadFixture(deployFixture);
      await expect(alerts.getAlert(0)).to.be.revertedWithCustomError(alerts, "UnknownAlert");
      await expect(alerts.getAlert(5)).to.be.revertedWithCustomError(alerts, "UnknownAlert");
      await expect(alerts.acknowledge(5)).to.be.revertedWithCustomError(alerts, "UnknownAlert");
    });
  });

  describe("адміністрування", () => {
    it("заміна оракула: стара адреса втрачає право, нова отримує", async () => {
      const ctx = await loadFixture(deployFixture);
      await expect(ctx.alerts.replaceOracle(ctx.oracle.address, ctx.stranger.address))
        .to.emit(ctx.alerts, "OracleReplaced").withArgs(ctx.oracle.address, ctx.stranger.address);
      await expect(ctx.careLog.connect(ctx.oracle).storeRecord(h("o1"), ctx.patient.address))
        .to.be.revertedWithCustomError(ctx.careLog, "AccessControlUnauthorizedAccount");
      await ctx.careLog.connect(ctx.stranger).storeRecord(h("o1"), ctx.patient.address);
      await expect(ctx.alerts.connect(ctx.oracle).raiseAlert(ctx.device, 9000, 2, ctx.model, h("o1")))
        .to.be.revertedWithCustomError(ctx.alerts, "AccessControlUnauthorizedAccount");
      await expect(ctx.alerts.connect(ctx.stranger).raiseAlert(ctx.device, 9000, 2, ctx.model, h("o1")))
        .to.emit(ctx.alerts, "AlertRaised");
      await expect(ctx.alerts.replaceOracle(ctx.oracle.address, ctx.doctor.address)).to.be.revertedWithCustomError(ctx.alerts, "NotOracle");
      await expect(ctx.alerts.replaceOracle(ctx.stranger.address, ethers.ZeroAddress)).to.be.revertedWithCustomError(ctx.alerts, "ZeroAddress");
    });

    it("змінює таймаути в допустимих межах", async () => {
      const { alerts, stranger } = await loadFixture(deployFixture);
      await expect(alerts.setTimeouts(60, 90)).to.emit(alerts, "TimeoutsChanged").withArgs(60, 90);
      expect(await alerts.ackTimeout()).to.equal(60n);
      await expect(alerts.setTimeouts(60, 5)).to.be.revertedWithCustomError(alerts, "InvalidTimeout").withArgs(5);
      await expect(alerts.connect(stranger).setTimeouts(60, 90)).to.be.revertedWithCustomError(alerts, "AccessControlUnauthorizedAccount");
    });

    it("аварійна зупинка блокує нові тривоги і всі переходи", async () => {
      const ctx = await loadFixture(deployFixture);
      const { alertId } = await raise(ctx, "p1");
      await expect(ctx.alerts.connect(ctx.stranger).pause()).to.be.revertedWithCustomError(ctx.alerts, "AccessControlUnauthorizedAccount");
      await ctx.alerts.pause();
      await ctx.careLog.connect(ctx.oracle).storeRecord(h("p2"), ctx.patient.address);
      await expect(ctx.alerts.connect(ctx.oracle).raiseAlert(ctx.device, 9000, 2, ctx.model, h("p2"))).to.be.revertedWithCustomError(ctx.alerts, "EnforcedPause");
      await expect(ctx.alerts.connect(ctx.doctor).acknowledge(alertId)).to.be.revertedWithCustomError(ctx.alerts, "EnforcedPause");
      await expect(ctx.alerts.escalate(alertId)).to.be.revertedWithCustomError(ctx.alerts, "EnforcedPause");
      await expect(ctx.alerts.connect(ctx.doctor).resolve(alertId, true, ethers.ZeroHash)).to.be.revertedWithCustomError(ctx.alerts, "EnforcedPause");
      await ctx.alerts.unpause();
      await expect(ctx.alerts.connect(ctx.doctor).acknowledge(alertId)).to.emit(ctx.alerts, "AlertAcknowledged");
    });

    it("читає тривоги частинами", async () => {
      const ctx = await loadFixture(deployFixture);
      for (let i = 0; i < 5; i++) await raise(ctx, `page-${i}`);
      expect(await ctx.alerts.alertCount()).to.equal(5n);
      const p1 = await ctx.alerts.getAlerts(0, 2);
      const p3 = await ctx.alerts.getAlerts(4, 10);
      expect(p1.length).to.equal(2);
      expect(p1[0].inputHash).to.equal(h("page-0"));
      expect(p3.length).to.equal(1);
      expect((await ctx.alerts.getAlerts(5, 10)).length).to.equal(0);
    });
  });
});
