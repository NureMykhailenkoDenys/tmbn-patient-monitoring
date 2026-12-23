const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");
const { deployFixture, h } = require("./fixture");

describe("CareLog", () => {
  async function withRecord() {
    const ctx = await deployFixture();
    const data = h("ecg-window-A");
    await ctx.careLog.connect(ctx.oracle).storeRecord(data, ctx.patient.address);
    return { ...ctx, data };
  }

  it("пацієнт надає згоду лікарю, повторна згода відхиляється", async () => {
    const { careLog, patient, doctor } = await loadFixture(deployFixture);
    await expect(careLog.connect(patient).grantConsent(doctor.address))
      .to.emit(careLog, "ConsentGranted").withArgs(patient.address, doctor.address);
    await expect(careLog.connect(patient).grantConsent(doctor.address))
      .to.be.revertedWithCustomError(careLog, "ConsentAlreadyGiven");
    await expect(careLog.connect(patient).grantConsent(ethers.ZeroAddress))
      .to.be.revertedWithCustomError(careLog, "ZeroAddress");
  });

  it("відкликати можна лише надану згоду", async () => {
    const { careLog, patient, doctor } = await loadFixture(deployFixture);
    await expect(careLog.connect(patient).revokeConsent(doctor.address)).to.be.revertedWithCustomError(careLog, "NoConsent");
    await careLog.connect(patient).grantConsent(doctor.address);
    await expect(careLog.connect(patient).revokeConsent(doctor.address))
      .to.emit(careLog, "ConsentRevoked").withArgs(patient.address, doctor.address);
  });

  it("зберігати хеш запису може лише оракул, дублікат відхиляється", async () => {
    const { careLog, oracle, patient, stranger, data } = await loadFixture(withRecord);
    await expect(careLog.connect(stranger).storeRecord(h("B"), patient.address))
      .to.be.revertedWithCustomError(careLog, "AccessControlUnauthorizedAccount");
    await expect(careLog.connect(oracle).storeRecord(data, patient.address))
      .to.be.revertedWithCustomError(careLog, "RecordExists").withArgs(data);
    await expect(careLog.connect(oracle).storeRecord(h("C"), ethers.ZeroAddress))
      .to.be.revertedWithCustomError(careLog, "ZeroAddress");
    await expect(careLog.connect(oracle).storeRecord(h("D"), patient.address))
      .to.emit(careLog, "RecordStored").withArgs(h("D"), patient.address);
  });

  it("лікар зі згодою відкриває запис, доступ потрапляє в журнал", async () => {
    const { careLog, patient, doctor, data } = await loadFixture(withRecord);
    await careLog.connect(patient).grantConsent(doctor.address);
    await expect(careLog.connect(doctor).accessRecord(data))
      .to.emit(careLog, "AccessLogged").withArgs(data, doctor.address, patient.address, false);
  });

  it("без згоди доступ відхиляється, невідомий запис – помилка", async () => {
    const { careLog, doctor, patient, data } = await loadFixture(withRecord);
    await expect(careLog.connect(doctor).accessRecord(data))
      .to.be.revertedWithCustomError(careLog, "NoAccess").withArgs(doctor.address, patient.address);
    await expect(careLog.connect(doctor).accessRecord(h("missing")))
      .to.be.revertedWithCustomError(careLog, "UnknownRecord");
  });

  it("після відкликання згоди запит лікаря відхиляється (ФВ-11)", async () => {
    const { careLog, patient, doctor, data } = await loadFixture(withRecord);
    await careLog.connect(patient).grantConsent(doctor.address);
    await careLog.connect(patient).revokeConsent(doctor.address);
    await expect(careLog.connect(doctor).accessRecord(data)).to.be.revertedWithCustomError(careLog, "NoAccess");
    expect(await careLog.hasAccess(patient.address, doctor.address)).to.equal(false);
  });

  it("перевірка цілісності: справжній файл знаходиться, змінений – ні", async () => {
    const { careLog, patient } = await loadFixture(withRecord);
    const ok = await careLog.verifyRecord(h("ecg-window-A"));
    expect(ok.exists).to.equal(true);
    expect(ok.patient).to.equal(patient.address);
    const bad = await careLog.verifyRecord(h("ecg-window-A "));
    expect(bad.exists).to.equal(false);
  });

  it("екстрений доступ і журнал реакцій доступні лише контракту тривог", async () => {
    const { careLog, stranger, patient, doctor } = await loadFixture(deployFixture);
    await expect(careLog.connect(stranger).grantEmergencyAccess(patient.address, doctor.address, 1n))
      .to.be.revertedWithCustomError(careLog, "AccessControlUnauthorizedAccount");
    await expect(careLog.connect(stranger).logReaction(1, doctor.address, 2))
      .to.be.revertedWithCustomError(careLog, "AccessControlUnauthorizedAccount");
  });

  it("екстрений доступ закінчується в зазначений час", async () => {
    const { careLog, admin, patient, duty1, data } = await loadFixture(withRecord);
    await careLog.grantRole(await careLog.ALERT_MANAGER_ROLE(), admin.address);
    const until = (await time.latest()) + 300;
    await expect(careLog.grantEmergencyAccess(patient.address, duty1.address, until))
      .to.emit(careLog, "EmergencyAccessGranted").withArgs(patient.address, duty1.address, until);
    await expect(careLog.connect(duty1).accessRecord(data))
      .to.emit(careLog, "AccessLogged").withArgs(data, duty1.address, patient.address, true);
    await time.increaseTo(until + 1);
    await expect(careLog.connect(duty1).accessRecord(data)).to.be.revertedWithCustomError(careLog, "NoAccess");
  });

  it("аварійна зупинка блокує згоди, записи і доступ, але не відкликання згоди", async () => {
    const { careLog, oracle, patient, doctor, data } = await loadFixture(withRecord);
    await careLog.connect(patient).grantConsent(doctor.address);
    await careLog.pause();
    await expect(careLog.connect(patient).grantConsent(oracle.address)).to.be.revertedWithCustomError(careLog, "EnforcedPause");
    await expect(careLog.connect(oracle).storeRecord(h("E"), patient.address)).to.be.revertedWithCustomError(careLog, "EnforcedPause");
    await expect(careLog.connect(doctor).accessRecord(data)).to.be.revertedWithCustomError(careLog, "EnforcedPause");
    await expect(careLog.connect(patient).revokeConsent(doctor.address)).to.emit(careLog, "ConsentRevoked");
    await careLog.unpause();
    await expect(careLog.connect(oracle).storeRecord(h("E"), patient.address)).to.emit(careLog, "RecordStored");
  });

  it("конструктор відхиляє нульового адміністратора", async () => {
    const F = await ethers.getContractFactory("CareLog");
    await expect(F.deploy(ethers.ZeroAddress)).to.be.revertedWithCustomError(F, "ZeroAddress");
  });
});
