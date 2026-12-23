import { useCallback, useEffect, useMemo, useState } from "react";
import { BrowserProvider, Contract, Interface, formatEther, parseEther } from "ethers";
import C from "./contracts.json";

const D = C.d;
const STATE = ["Активна", "Успішна", "Провалена", "Виплачено автору"];
const MSG = {
  NotCreator: "Створювати кампанії може лише схвалений автор. Подайте заявку і дочекайтеся схвалення.",
  InvalidGoal: "Ціль має бути більшою за нуль.",
  InvalidDuration: "Тривалість кампанії – від 1 години до 90 днів.",
  ZeroAmount: "Сума має бути більшою за нуль.",
  WrongState: "Ця дія недоступна в поточному стані кампанії.",
  NotCampaignCreator: "Забрати кошти може лише автор кампанії.",
  NothingToRefund: "У цій кампанії у вас немає внеску.",
  AlreadyClaimed: "Винагороду вже отримано.",
  TransferFailed: "Не вдалося надіслати кошти отримувачу.",
  EnforcedPause: "Платформу тимчасово зупинено адміністратором.",
  AlreadyApplied: "Заявку вже подано.",
  EmptyName: "Вкажіть ім'я автора.",
  NotPending: "Заявка не очікує схвалення.",
  AccessControlUnauthorizedAccount: "У вашого облікового запису немає потрібної ролі.",
};
const ifaces = Object.values(C.abi).map((a) => new Interface(a));

function explain(e) {
  if (e?.code === "ACTION_REJECTED" || e?.info?.error?.code === 4001) return "Транзакцію скасовано в гаманці.";
  const data = e?.data || e?.info?.error?.data || e?.error?.data;
  for (const i of ifaces) {
    try { const p = i.parseError(typeof data === "string" ? data : data?.data); if (p) return MSG[p.name] || p.name; } catch { /* інший контракт */ }
  }
  const k = Object.keys(MSG).find((n) => String(e?.message).includes(n));
  return k ? MSG[k] : e?.shortMessage || e?.message;
}
const short = (a) => (a ? `${a.slice(0, 6)}…${a.slice(-4)}` : "");
const txUrl = (h) => (C.network === "sepolia" ? `https://sepolia.etherscan.io/tx/${h}` : null);

export default function App() {
  const [w, setW] = useState(null);
  const [roles, setRoles] = useState({});
  const [list, setList] = useState([]);
  const [titles, setTitles] = useState({});
  const [pending, setPending] = useState([]);
  const [txs, setTxs] = useState([]);
  const [err, setErr] = useState(null);
  const [tick, setTick] = useState(0);
  const [form, setForm] = useState({ name: "", title: "", goal: "1", hours: "24" });
  const [amount, setAmount] = useState({});
  const [bal, setBal] = useState("0");

  const c = useMemo(() => w && {
    reg: new Contract(D.CreatorRegistry, C.abi.CreatorRegistry, w.signer),
    tok: new Contract(D.RewardToken, C.abi.RewardToken, w.signer),
    crowd: new Contract(D.Crowdfunding, C.abi.Crowdfunding, w.signer),
  }, [w]);

  const connect = async () => {
    try {
      if (!window.ethereum) throw new Error("Встановіть MetaMask.");
      const provider = new BrowserProvider(window.ethereum);
      const [account] = await provider.send("eth_requestAccounts", []);
      const chainId = Number((await provider.getNetwork()).chainId);
      setW({ provider, account, chainId, signer: await provider.getSigner() });
      setErr(null);
    } catch (e) { setErr(explain(e)); }
  };

  const load = useCallback(async () => {
    if (!c || w.chainId !== D.chainId) return;
    const verifier = await c.reg.hasRole(await c.reg.VERIFIER_ROLE(), w.account);
    const admin = await c.crowd.hasRole("0x" + "0".repeat(64), w.account);
    const creator = await c.reg.isCreator(w.account);
    const status = Number((await c.reg.creatorOf(w.account)).status);
    setRoles({ verifier, admin, creator, status });
    const n = await c.crowd.campaignCount();
    const page = n ? await c.crowd.getCampaigns(0, n) : [];
    const rows = await Promise.all(page.map(async (cp, i) => ({ id: i, cp, state: Number(await c.crowd.stateOf(i)),
      mine: await c.crowd.contributionOf(i, w.account), claimed: await c.crowd.rewardClaimed(i, w.account) })));
    setList(rows.reverse());
    const ev = await c.crowd.queryFilter(c.crowd.filters.CampaignCreated(), D.fromBlock);
    setTitles(Object.fromEntries(ev.map((e) => [Number(e.args.id), e.args.title])));
    if (verifier) {
      const apps = await c.reg.queryFilter(c.reg.filters.CreatorApplied(), D.fromBlock);
      const st = await Promise.all(apps.map(async (e) => ({ a: e.args.creator, name: e.args.name, s: Number((await c.reg.creatorOf(e.args.creator)).status) })));
      setPending(st.filter((x) => x.s === 1));
    }
    setBal(formatEther(await c.tok.balanceOf(w.account)));
  }, [c, w]);
  useEffect(() => { load(); }, [load, tick]);

  // сторінка оновлюється сама, коли контракт генерує подію
  useEffect(() => {
    if (!c) return;
    const h = () => setTick((x) => x + 1);
    c.crowd.on("*", h); c.reg.on("*", h);
    return () => { c.crowd.off("*", h); c.reg.off("*", h); };
  }, [c]);

  const run = async (label, fn) => {
    const id = Date.now();
    const upd = (p) => setTxs((l) => l.map((t) => (t.id === id ? { ...t, ...p } : t)));
    setTxs((l) => [{ id, label, status: "pending" }, ...l].slice(0, 5));
    try {
      const tx = await fn();
      upd({ hash: tx.hash });
      const r = await tx.wait();
      upd({ status: "ok", block: r.blockNumber });
      setTick((x) => x + 1);
    } catch (e) { upd({ status: "error", error: explain(e) }); }
  };

  const wrong = w && w.chainId !== D.chainId;
  return (
    <div className="app">
      <header>
        <h1>Краудфандинг з поверненням коштів</h1>
        <span className="net">мережа: {C.network}</span>
        {w ? <span><code>{short(w.account)}</code> · {[roles.admin && "адміністратор", roles.verifier && "верифікатор", roles.creator && "автор"].filter(Boolean).join(", ") || "вкладник"} · {bal} BKR</span>
           : <button className="primary" onClick={connect}>Підключити MetaMask</button>}
      </header>
      {err && <div className="err banner">{err}</div>}
      {wrong && <div className="err banner">Гаманець у мережі {w.chainId}, а контракти – у {C.network} ({D.chainId}).
        <button onClick={async () => { await window.ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId: "0x" + D.chainId.toString(16) }] }); connect(); }}>Перемкнути мережу</button></div>}
      <div className="txs">{txs.map((t) => (
        <div key={t.id} className={`tx ${t.status}`}><b>{t.label}</b> · {t.status === "pending" ? "очікує підтвердження" : t.status === "ok" ? `підтверджено в блоці ${t.block}` : "помилка"}
          {t.hash && <> · tx <code>{txUrl(t.hash) ? <a href={txUrl(t.hash)} target="_blank">{short(t.hash)}</a> : t.hash}</code></>}
          {t.error && <div className="err">{t.error}</div>}</div>))}</div>
      {w && !wrong && (
        <>
          {roles.verifier && (
            <div className="card"><h2>Заявки авторів</h2>
              {pending.length === 0 ? <p>Нових заявок немає.</p> : pending.map((p) => (
                <div className="row" key={p.a}><b>{p.name}</b> <code>{p.a}</code>
                  <button className="primary" onClick={() => run(`Схвалити ${p.name}`, () => c.reg.approve(p.a))}>Схвалити</button></div>))}
            </div>)}
          {!roles.creator && roles.status === 0 && (
            <div className="card"><h2>Стати автором кампаній</h2><div className="row">
              <input placeholder="Ім'я автора" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              <button className="primary" onClick={() => run("Заявка автора", () => c.reg.applyAsCreator(form.name))}>Подати заявку</button></div></div>)}
          {roles.status === 1 && <div className="card">Заявку на статус автора подано, очікує схвалення верифікатором.</div>}
          {roles.creator && (
            <div className="card"><h2>Нова кампанія</h2><div className="row">
              <input placeholder="Назва" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} size={30} />
              <input placeholder="Ціль, ETH" value={form.goal} onChange={(e) => setForm({ ...form, goal: e.target.value })} size={8} />
              <input placeholder="Тривалість, год" value={form.hours} onChange={(e) => setForm({ ...form, hours: e.target.value })} size={8} />
              <button className="primary" onClick={() => run(`Створити «${form.title}»`, () => c.crowd.create(parseEther(form.goal || "0"), BigInt(Math.round(Number(form.hours) * 3600)), form.title))}>Створити</button>
            </div></div>)}
          <div className="card"><h2>Кампанії</h2>
            <table><thead><tr><th>#</th><th>Назва</th><th>Автор</th><th>Зібрано / ціль, ETH</th><th>Дедлайн</th><th>Стан</th><th>Мій внесок</th><th>Дії</th></tr></thead>
              <tbody>{list.map(({ id, cp, state, mine, claimed }) => {
                const own = cp.creator.toLowerCase() === w.account.toLowerCase();
                return (
                  <tr key={id} className={own ? "mine" : ""}>
                    <td>{id}</td><td>{titles[id]}</td><td><code>{short(cp.creator)}</code></td>
                    <td>{formatEther(cp.raised)} / {formatEther(cp.goal)}</td>
                    <td>{new Date(Number(cp.deadline) * 1000).toLocaleString("uk-UA")}</td><td>{STATE[state]}</td>
                    <td>{formatEther(mine)}</td>
                    <td><div className="row">
                      {state === 0 && <><input size={5} value={amount[id] ?? "0.5"} onChange={(e) => setAmount({ ...amount, [id]: e.target.value })} />
                        <button className="primary" onClick={() => run(`Внесок у #${id}`, () => c.crowd.contribute(id, { value: parseEther(amount[id] ?? "0.5") }))}>Внести</button></>}
                      {state === 1 && own && <button className="primary" onClick={() => run(`Забрати кошти #${id}`, () => c.crowd.withdraw(id))}>Забрати кошти</button>}
                      {state === 2 && <button onClick={() => run(`Повернути внесок #${id}`, () => c.crowd.refund(id))}>Повернути внесок</button>}
                      {(state === 1 || state === 3) && mine > 0n && !claimed && <button onClick={() => run(`Винагорода #${id}`, () => c.crowd.claimReward(id))}>Отримати BKR</button>}
                    </div></td>
                  </tr>);
              })}</tbody></table>
          </div>
        </>)}
    </div>
  );
}
