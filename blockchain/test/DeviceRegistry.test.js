const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture } = require("@nomicfoundation/hardhat-network-helpers");
const { deployFixture, id } = require("./fixture");

describe("DeviceRegistry", () => {
  it("реєструє пристрій і генерує DeviceRegistered", async () => {
    const { registry, patient } = await loadFixture(deployFixture);
    const dev = id("ECG-PATCH-0002");
    await expect(registry.registerDevice(dev, patient.address))
      .to.emit(registry, "DeviceRegistered").withArgs(dev, patient.address);
    const d = await registry.getDevice(dev);
    expect(d.patient).to.equal(patient.address);
    expect(d.active).to.equal(true);
  });

  it("відхиляє повторну реєстрацію пристрою", async () => {
    const { registry, patient, device } = await loadFixture(deployFixture);
    await expect(registry.registerDevice(device, patient.address))
      .to.be.revertedWithCustomError(registry, "DeviceExists").withArgs(device);
  });

  it("відхиляє нульову адресу пацієнта і нульового адміністратора", async () => {
    const { registry } = await loadFixture(deployFixture);
    await expect(registry.registerDevice(id("X"), ethers.ZeroAddress))
      .to.be.revertedWithCustomError(registry, "ZeroAddress");
    await expect(registry.assignDoctor(ethers.ZeroAddress, ethers.ZeroAddress))
      .to.be.revertedWithCustomError(registry, "ZeroAddress");
    const F = await ethers.getContractFactory("DeviceRegistry");
    await expect(F.deploy(ethers.ZeroAddress)).to.be.revertedWithCustomError(registry, "ZeroAddress");
  });

  it("не дозволяє реєструвати пристрій без ролі адміністратора", async () => {
    const { registry, stranger, patient } = await loadFixture(deployFixture);
    await expect(registry.connect(stranger).registerDevice(id("Y"), patient.address))
      .to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount");
  });

  it("деактивує пристрій один раз, невідомий пристрій – помилка", async () => {
    const { registry, device } = await loadFixture(deployFixture);
    await expect(registry.deactivateDevice(device)).to.emit(registry, "DeviceDeactivated").withArgs(device);
    const [, active] = await registry.deviceInfo(device);
    expect(active).to.equal(false);
    await expect(registry.deactivateDevice(device)).to.be.revertedWithCustomError(registry, "DeviceInactive");
    await expect(registry.deactivateDevice(id("none"))).to.be.revertedWithCustomError(registry, "UnknownDevice");
  });

  it("призначає лише адресу з роллю DOCTOR_ROLE", async () => {
    const { registry, patient, stranger, duty1 } = await loadFixture(deployFixture);
    await expect(registry.assignDoctor(patient.address, stranger.address))
      .to.be.revertedWithCustomError(registry, "NotADoctor").withArgs(stranger.address);
    await expect(registry.assignDoctor(patient.address, duty1.address))
      .to.emit(registry, "DoctorAssigned").withArgs(patient.address, duty1.address);
    expect(await registry.doctorOf(patient.address)).to.equal(duty1.address);
  });

  it("додає чергового лікаря, видає DUTY_ROLE і не допускає дублікатів", async () => {
    const { registry, doctor, duty1, stranger } = await loadFixture(deployFixture);
    await expect(registry.addDutyDoctor(doctor.address)).to.emit(registry, "DutyDoctorAdded").withArgs(doctor.address);
    expect(await registry.hasRole(await registry.DUTY_ROLE(), doctor.address)).to.equal(true);
    expect(await registry.dutyCount()).to.equal(3n);
    await expect(registry.addDutyDoctor(duty1.address)).to.be.revertedWithCustomError(registry, "AlreadyOnDuty");
    await expect(registry.addDutyDoctor(stranger.address)).to.be.revertedWithCustomError(registry, "NotADoctor");
  });

  it("видаляє чергового зі списку заміною останнім елементом", async () => {
    const { registry, duty1, duty2, doctor } = await loadFixture(deployFixture);
    await expect(registry.removeDutyDoctor(duty1.address)).to.emit(registry, "DutyDoctorRemoved").withArgs(duty1.address);
    expect(await registry.dutyCount()).to.equal(1n);
    expect(await registry.pickDutyDoctor(0, ethers.ZeroAddress)).to.equal(duty2.address);
    expect(await registry.hasRole(await registry.DUTY_ROLE(), duty1.address)).to.equal(false);
    await expect(registry.removeDutyDoctor(duty1.address)).to.be.revertedWithCustomError(registry, "NotOnDuty");
    await expect(registry.removeDutyDoctor(doctor.address)).to.be.revertedWithCustomError(registry, "NotOnDuty");
  });

  it("обирає чергового за круговою чергою і оминає поточного відповідального", async () => {
    const { registry, duty1, duty2 } = await loadFixture(deployFixture);
    expect(await registry.pickDutyDoctor(0, ethers.ZeroAddress)).to.equal(duty1.address);
    expect(await registry.pickDutyDoctor(1, ethers.ZeroAddress)).to.equal(duty2.address);
    expect(await registry.pickDutyDoctor(0, duty1.address)).to.equal(duty2.address);
  });

  it("повертає NoDutyDoctor, якщо чергових немає", async () => {
    const { registry, duty1, duty2 } = await loadFixture(deployFixture);
    await registry.removeDutyDoctor(duty1.address);
    await registry.removeDutyDoctor(duty2.address);
    await expect(registry.pickDutyDoctor(0, ethers.ZeroAddress)).to.be.revertedWithCustomError(registry, "NoDutyDoctor");
  });

  it("аварійна зупинка блокує реєстрацію, зняття – відновлює", async () => {
    const { registry, patient, stranger } = await loadFixture(deployFixture);
    await expect(registry.connect(stranger).pause()).to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount");
    await registry.pause();
    await expect(registry.registerDevice(id("Z"), patient.address)).to.be.revertedWithCustomError(registry, "EnforcedPause");
    await registry.unpause();
    await expect(registry.registerDevice(id("Z"), patient.address)).to.emit(registry, "DeviceRegistered");
  });
});
