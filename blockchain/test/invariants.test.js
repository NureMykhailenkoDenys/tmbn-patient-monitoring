// Фазинг: випадкові послідовності дій над трьома контрактами. Після кожної дії перевіряються інваріанти,
// а сам результат виклику порівнюється з простою моделлю автомата на JavaScript.
// Зерно фіксоване, тому прогін відтворюється; FUZZ_RUNS і FUZZ_STEPS змінюють обсяг, FUZZ_SEED – зерно.
const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");
const { deployFixture, ACK, ESC, h } = require("./fixture");

const RUNS = Number(process.env.FUZZ_RUNS || 10);
const STEPS = Number(process.env.FUZZ_STEPS || 100);
const SEED = Number(process.env.FUZZ_SEED || 2026);
const [RAISED, ACKED, ESCALATED, RESOLVED, FALSE_ALARM] = [1, 2, 3, 4, 5];
const OPEN = [RAISED, ESCALATED];

function rng(seed) { // mulberry32
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

class Fuzzer {
  constructor(ctx, seed) {
    Object.assign(this, ctx);
    this.rnd = rng(seed);
    this.seed = seed;
    this.model = [];        // очікуваний стан тривог
    this.stored = [];       // хеші збережених записів
    this.owner = {};        // хеш -> пацієнт на момент запису
    this.current = this.oracle;   // чинний оракул; змінюється дією replaceOracle
    this.n = 0;
    this.trace = [];
    this.stats = { ok: 0, reverted: 0, byAction: {} };
  }
  int(n) { return Math.floor(this.rnd() * n); }
  pick(a) { return a[this.int(a.length)]; }

  /// Виконує транзакцію і порівнює успіх чи відмову з передбаченням моделі
  async call(name, should, fn) {
    let ok = true;
    try { await (await fn()).wait(); } catch (e) {
      if (!/reverted/.test(e.message)) throw e;
      ok = false;
    }
    this.trace.push(`${name}:${ok ? "ok" : "revert"}`);
    const s = (this.stats.byAction[name] = this.stats.byAction[name] || { ok: 0, reverted: 0 });
    s[ok ? "ok" : "reverted"]++;
    this.stats[ok ? "ok" : "reverted"]++;
    expect(ok, `зерно ${this.seed}, крок ${this.trace.length}: ${this.trace.slice(-8).join(" → ")}`).to.equal(should);
    return ok;
  }

  async step() {
    const people = [this.doctor, this.duty1, this.duty2, this.oracle, this.stranger, this.patient];
    const who = this.pick(people);
    // переважно працюємо з трьома останніми тривогами, щоб вони проходили довгі ланцюжки переходів
    const total = this.model.length;
    let id = total ? (this.rnd() < 0.8 ? total - this.int(Math.min(3, total)) : 1 + this.int(total)) : 1;
    let action = this.pick(["store", "raise", "ack", "escalate", "reassign", "resolve", "replace", "time"]);
    let guided = false;
    const now = BigInt(await time.latest());
    // половина кроків спрямована: веде незакриту тривогу до меж автомата (дедлайн, ліміт ескалацій),
    // куди суто випадкова послідовність потрапляє рідко
    const open = this.model.findIndex((x) => x.state <= ESCALATED);
    if (open >= 0 && this.rnd() < 0.5) {
      const x = this.model[open];
      id = open + 1;
      guided = true;
      if (x.state === ACKED) action = "resolve";
      else if (now + 1n <= x.deadline) action = this.rnd() < 0.2 ? "ack" : "time";
      else action = this.rnd() < 0.2 ? "ack" : x.esc < 3 ? "escalate" : "reassign";
    }
    const m = this.model[id - 1];
    const late = async (extra = 1) => BigInt(await time.latest()) + BigInt(extra) > m.deadline;
    const actor = m && (guided || this.rnd() < 0.3) ? people.find((p) => p.address === m.responder) : who;
    switch (action) {
      case "store": {
        const isOracle = who.address === this.current.address || this.rnd() < 0.6;
        const caller = isOracle ? this.current : who;
        const dup = this.stored.length && this.rnd() < 0.2;
        const hash = dup ? this.pick(this.stored) : h(`fuzz-${this.seed}-${this.n++}`);
        const owner = this.rnd() < 0.85 ? this.patient.address : this.stranger.address;
        if (await this.call("storeRecord", isOracle && !dup, () => this.careLog.connect(caller).storeRecord(hash, owner))) {
          this.stored.push(hash);
          this.owner[hash] = owner;
        }
        return;
      }
      case "raise": {
        const isOracle = this.rnd() < 0.9;
        let hash = this.stored.length && this.rnd() < 0.3 ? this.pick(this.stored) : null;
        if (!hash) {
          hash = h(`fuzz-${this.seed}-${this.n++}`);
          if (this.rnd() < 0.9) {
            await (await this.careLog.connect(this.current).storeRecord(hash, this.patient.address)).wait();
            this.stored.push(hash);
            this.owner[hash] = this.patient.address;
          }
        }
        const score = this.int(11000), label = this.int(5);
        const used = this.model.some((x) => x.input === hash);
        const should = isOracle && score <= 10000 && label >= 1 && label <= 3 && !used
          && this.owner[hash] === this.patient.address;
        const caller = isOracle ? this.current : this.stranger;
        if (await this.call("raiseAlert", should,
          () => this.alerts.connect(caller).raiseAlert(this.device, score, label, this.model_, hash))) {
          this.model.push({ input: hash, state: RAISED, esc: 0, manual: 0, responder: this.doctor.address,
                            deadline: BigInt(await time.latest()) + BigInt(ACK), log: 0 });
        }
        return;
      }
      case "ack": {
        if (!m) return;
        const should = OPEN.includes(m.state) && actor.address === m.responder && !(await late());
        if (await this.call("acknowledge", should, () => this.alerts.connect(actor).acknowledge(id))) {
          m.state = ACKED; m.log++;
        }
        return;
      }
      case "escalate": {
        if (!m) return;
        const should = OPEN.includes(m.state) && m.esc < 3 && (await late());
        if (await this.call("escalate", should, () => this.alerts.connect(who).escalate(id))) {
          const prev = m.responder;
          m.responder = (await this.alerts.getAlert(id)).responder;
          expect(m.responder, "ескалація має змінити лікаря").to.not.equal(prev);
          Object.assign(m, { state: ESCALATED, esc: m.esc + 1, log: m.log + 1,
                             deadline: BigInt(await time.latest()) + BigInt(ESC) });
        }
        return;
      }
      case "reassign": {
        if (!m) return;
        const byAdmin = this.rnd() < 0.8;
        const isDoc = [this.doctor, this.duty1, this.duty2].some((d) => d.address === who.address);
        const should = byAdmin && isDoc && m.state === ESCALATED && m.esc === 3 && (await late());
        if (await this.call("reassign", should,
          () => this.alerts.connect(byAdmin ? this.admin : this.stranger).reassign(id, who.address))) {
          Object.assign(m, { responder: who.address, manual: m.manual + 1, log: m.log + 1,
                             deadline: BigInt(await time.latest()) + BigInt(ESC) });
        }
        return;
      }
      case "resolve": {
        if (!m) return;
        const confirmed = this.rnd() < 0.5;
        const should = m.state === ACKED && actor.address === m.responder;
        if (await this.call("resolve", should, () => this.alerts.connect(actor).resolve(id, confirmed, h("note")))) {
          m.state = confirmed ? RESOLVED : FALSE_ALARM; m.log++;
        }
        return;
      }
      case "replace": {
        const next = this.current === this.oracle ? this.spare : this.oracle;
        const byAdmin = this.rnd() < 0.7, right = this.rnd() < 0.8;
        if (await this.call("replaceOracle", byAdmin && right, () => this.alerts
          .connect(byAdmin ? this.admin : this.stranger).replaceOracle(right ? this.current.address : next.address, next.address))) {
          this.current = next;
        }
        return;
      }
      default:
        // спрямований крок зупиняється одразу після дедлайну, інші – через довільний час
        await time.increase(guided ? Number(m.deadline - now) + 1 + this.int(40) : 1 + this.int(ESC));
        this.trace.push("time");
    }
  }

  async invariants() {
    const n = this.model.length;
    const hint = `зерно ${this.seed}, крок ${this.trace.length}: ${this.trace.slice(-8).join(" → ")}`;
    // І1: одне вікно ЕКГ дає не більше однієї тривоги, індекс вказує саме на неї
    expect(await this.alerts.alertCount(), hint).to.equal(BigInt(n));
    const list = await this.alerts.getAlerts(0, 1000);
    expect(new Set(list.map((a) => a.inputHash)).size, hint).to.equal(n);
    for (let i = 0; i < n; i++) {
      const a = list[i], m = this.model[i];
      expect(await this.alerts.alertByInput(a.inputHash), hint).to.equal(BigInt(i + 1));
      // І2: стан, відповідальний і дедлайн збігаються з моделлю автомата; з кінцевих станів виходу немає
      expect([Number(a.state), a.responder, a.deadline], hint).to.deep.equal([m.state, m.responder, m.deadline]);
      // І3: автоматичних ескалацій не більше трьох, відповідальний завжди має роль лікаря
      expect(Number(a.escalations), hint).to.equal(m.esc).and.to.be.at.most(3);
      expect(await this.registry.isDoctor(a.responder), hint).to.equal(true);
      // І4: кожна тривога спирається на запис того самого пацієнта в CareLog
      expect(await this.careLog.recordPatient(a.inputHash), hint).to.equal(a.patient);
      // І5: журнал реакцій лише зростає, рівно один запис на кожен перехід
      expect((await this.careLog.reactionsOf(i + 1)).length, hint).to.equal(m.log);
    }
    // І6: роль оракула в обох контрактах завжди має одна й та сама адреса
    for (const who of [this.oracle, this.spare]) {
      const should = who === this.current;
      expect(await this.alerts.hasRole(this.role, who.address), hint).to.equal(should);
      expect(await this.careLog.hasRole(this.role, who.address), hint).to.equal(should);
    }
  }
}

describe("Фазинг та інваріанти", function () {
  this.timeout(300000);
  const total = { ok: 0, reverted: 0, by: {} };

  for (let r = 0; r < RUNS; r++) {
    it(`випадкова послідовність №${r + 1}: ${STEPS} кроків, зерно ${SEED + r}`, async () => {
      const ctx = await loadFixture(deployFixture);
      const spare = (await ethers.getSigners())[7];
      const f = new Fuzzer({ ...ctx, model_: ctx.model, spare, role: await ctx.alerts.ORACLE_ROLE() }, SEED + r);
      for (let i = 0; i < STEPS; i++) {
        await f.step();
        await f.invariants();
      }
      total.ok += f.stats.ok;
      total.reverted += f.stats.reverted;
      for (const [k, v] of Object.entries(f.stats.byAction)) {
        const t = (total.by[k] = total.by[k] || { ok: 0, reverted: 0 });
        t.ok += v.ok; t.reverted += v.reverted;
      }
      // І7 (живучість): будь-яку відкриту тривогу можна довести до закриття
      for (let i = 0; i < f.model.length; i++) {
        const id = i + 1;
        let a = await ctx.alerts.getAlert(id);
        for (let k = 0; k < 5 && [1n, 3n].includes(a.state); k++) {
          if (BigInt(await time.latest()) + 1n <= a.deadline) {
            await ctx.alerts.connect(await ethers.getSigner(a.responder)).acknowledge(id);
          } else if (a.escalations < 3n) await ctx.alerts.escalate(id);
          else await ctx.alerts.reassign(id, ctx.doctor.address);
          a = await ctx.alerts.getAlert(id);
        }
        if (a.state === 2n) await ctx.alerts.connect(await ethers.getSigner(a.responder)).resolve(id, true, h("end"));
        expect((await ctx.alerts.getAlert(id)).state, `тривога ${id} зависла, зерно ${SEED + r}`).to.be.oneOf([4n, 5n]);
      }
    });
  }

  it("фазинг вхідних даних raiseAlert: приймаються лише коректні score і label", async () => {
    const ctx = await loadFixture(deployFixture);
    const rnd = rng(SEED);
    const edge = [0, 1, 9999, 10000, 10001, 65535];
    for (let i = 0; i < 150; i++) {
      const score = i < edge.length ? edge[i] : Math.floor(rnd() * 65536 * (rnd() < 0.5 ? 0.16 : 1));
      const label = i < edge.length ? 2 : Math.floor(rnd() * (rnd() < 0.5 ? 5 : 256));
      const input = h(`in-${i}`);
      await ctx.careLog.connect(ctx.oracle).storeRecord(input, ctx.patient.address);
      const call = ctx.alerts.connect(ctx.oracle).raiseAlert(ctx.device, score, label, ctx.model, input);
      if (score > 10000) await expect(call).to.be.revertedWithCustomError(ctx.alerts, "InvalidScore").withArgs(score);
      else if (label < 1 || label > 3) await expect(call).to.be.revertedWithCustomError(ctx.alerts, "InvalidLabel").withArgs(label);
      else await expect(call).to.emit(ctx.alerts, "AlertRaised");
    }
  });

  after(() => {
    console.log(`      виконано ${total.ok} успішних і ${total.reverted} відхилених викликів`);
    for (const [k, v] of Object.entries(total.by)) console.log(`        ${k.padEnd(13)} успішно ${String(v.ok).padStart(4)}, відхилено ${String(v.reverted).padStart(4)}`);
  });
});
