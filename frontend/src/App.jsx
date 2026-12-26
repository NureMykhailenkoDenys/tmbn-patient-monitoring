import { useCallback, useEffect, useMemo, useState } from "react";
import { getBytes } from "ethers";
import {
  ACTIONS, API, CHAIN_ID, D, LABELS, NETWORK, STATE_UA, connect, contracts, explainError,
  noteHash, queryEvents, roles as loadRoles, sha256Bytes, short, switchNetwork, txUrl,
} from "./chain";

function Tx({ t }) {
  const url = txUrl(t.hash);
  return (
    <div className={`tx ${t.status}`}>
      <b>{t.label}</b> · {t.status === "pending" ? "очікує підтвердження" : t.status === "ok" ? `підтверджено в блоці ${t.block}` : "помилка"}
      {t.hash && <> · tx <code>{url ? <a href={url} target="_blank">{short(t.hash, 10)}</a> : t.hash}</code></>}
      {t.error && <div className="err">{t.error}</div>}
    </div>
  );
}

function Ecg({ win, details }) {
  if (!win) return null;
  const s = win.samples, W = 900, H = 180;
  const lo = Math.min(...s), hi = Math.max(...s);
  const pts = s.map((v, i) => `${(i / s.length) * W},${H - ((v - lo) / (hi - lo + 1e-9)) * (H - 20) - 10}`).join(" ");
  const marks = (details?.beat_times || []).map((t, i) => ({ x: ((t - win.start_sec) * win.fs / s.length) * W, p: details.probs[i] }));
  return (
    <svg viewBox={`0 0 ${W} ${H + 18}`} className="ecg">
      <polyline points={pts} fill="none" stroke="#222" strokeWidth="1" />
      {marks.map((m, i) => (
        <g key={i}>
          <circle cx={m.x} cy={8} r={5} fill={m.p >= details.threshold ? "#c0392b" : "#7fb77e"} />
          <text x={m.x} y={H + 14} fontSize="10" textAnchor="middle">{m.p.toFixed(2)}</text>
        </g>
      ))}
    </svg>
  );
}

function Decision({ id, c, account, role, run, refresh }) {
  const [a, setA] = useState(null);
  const [dec, setDec] = useState(null);
  const [win, setWin] = useState(null);
  const [tx, setTx] = useState(null);
  const [log, setLog] = useState([]);
  const [integrity, setIntegrity] = useState(null);
  const [note, setNote] = useState("");
  const [doctor, setDoctor] = useState(D.doctor || "");
  const load = useCallback(async () => {
    const x = await c.alerts.getAlert(id);
    setA(x);
    const ev = await queryEvents(c.alerts, c.alerts.filters.AlertRaised(id));
    setTx(ev[0]?.transactionHash);
    setLog(await c.careLog.reactionsOf(id));
    const r = await fetch(`${API}/decisions/${x.inputHash}`);
    setDec(r.ok ? await r.json() : null);
    const f = await fetch(`${API}/records/${x.inputHash}`);
    setWin(f.ok ? await f.json() : null);
  }, [id, c]);
  useEffect(() => { load(); }, [load, refresh]);
  if (!a) return <p>Завантаження…</p>;
  const mine = a.responder.toLowerCase() === account.toLowerCase();
  const d = dec?.details;
  const check = async () => {
    const bytes = new Uint8Array(await (await fetch(`${API}/records/${a.inputHash}`)).arrayBuffer());
    const h = sha256Bytes(bytes);
    const [exists, patient] = await c.careLog.verifyRecord(h);
    setIntegrity({ h, ok: exists && h === a.inputHash, patient });
  };
  return (
    <div className="card">
      <h2>Рішення моделі – тривога #{id.toString()}</h2>
      <div className="grid">
        <div><span>Результат</span><b>{d ? `${d.n_abnormal} аномальних скорочень з ${d.n_beats}` : "аномалія"}</b></div>
        <div><span>Упевненість моделі</span><b>{(Number(a.score) / 100).toFixed(1)} %</b></div>
        <div><span>Клас</span><b>{LABELS[Number(a.label)]}</b></div>
        <div><span>Стан</span><b>{STATE_UA[Number(a.state)]}</b></div>
        <div><span>Версія моделі</span><code>{short(a.modelVersion, 10)}</code></div>
        <div><span>Хеш вхідних даних</span><code>{short(a.inputHash, 10)}</code></div>
        <div><span>Відповідальний</span><code>{short(a.responder)}</code>{mine && " (ви)"}</div>
        <div><span>Дедлайн</span><b>{new Date(Number(a.deadline) * 1000).toLocaleTimeString("uk-UA")}</b></div>
        <div><span>Транзакція в ланцюгу</span><code>{tx ? (txUrl(tx) ? <a href={txUrl(tx)} target="_blank">{short(tx, 10)}</a> : short(tx, 10)) : "—"}</code></div>
      </div>
      {d && (
        <>
          <h3>Головні чинники рішення (SHAP, найімовірніше аномальне скорочення)</h3>
          <table><thead><tr><th>Ознака</th><th>Значення</th><th>Внесок</th></tr></thead>
            <tbody>{d.factors.map((f) => (
              <tr key={f.feature}><td>{f.feature}</td><td>{f.value}</td><td className={f.shap > 0 ? "up" : "down"}>{f.shap > 0 ? "+" : ""}{f.shap}</td></tr>
            ))}</tbody></table>
        </>
      )}
      <h3>Вікно ЕКГ (10 с) і ймовірність аномалії для кожного скорочення</h3>
      <Ecg win={win} details={d} />
      <div className="row">
        <button onClick={check}>Перевірити цілісність файлу</button>
        {integrity && <span className={integrity.ok ? "ok" : "bad"}>{integrity.ok ? "✔ SHA-256 файлу збігається із записом у ланцюгу" : "✖ хеш файлу не збігається із записом у ланцюгу"} ({short(integrity.h, 8)})</span>}
      </div>
      <div className="row">
        <button onClick={() => run("Відкрити запис (журнал доступу)", () => c.careLog.accessRecord(a.inputHash))}>Відкрити запис ЕКГ</button>
        {(a.state === 1n || a.state === 3n) && <button className="primary" onClick={() => run(`Підтвердити тривогу #${id}`, () => c.alerts.acknowledge(id), load)}>Підтвердити тривогу</button>}
        {a.state === 2n && (
          <>
            <input placeholder="Висновок лікаря" value={note} onChange={(e) => setNote(e.target.value)} />
            <button className="primary" onClick={() => run(`Закрити #${id}: аномалія підтверджена`, () => c.alerts.resolve(id, true, noteHash(note)), load)}>Аномалію підтверджено</button>
            <button onClick={() => run(`Закрити #${id}: хибна тривога`, () => c.alerts.resolve(id, false, noteHash(note)), load)}>Хибна тривога</button>
          </>
        )}
      </div>
      {role.admin && a.state === 3n && a.escalations === 3n && Number(a.deadline) * 1000 < Date.now() && (
        <div className="row">
          <span>Ескалації вичерпано, призначте лікаря вручну:</span>
          <input value={doctor} onChange={(e) => setDoctor(e.target.value)} placeholder="Адреса лікаря" size={46} />
          <button className="primary" onClick={() => run(`Призначити лікаря для #${id}`, () => c.alerts.reassign(id, doctor), load)}>Призначити</button>
        </div>
      )}
      <h3>Журнал реакцій (з ланцюга)</h3>
      <ul>{log.map((r, i) => <li key={i}>{new Date(Number(r.timestamp) * 1000).toLocaleTimeString("uk-UA")} – {ACTIONS[Number(r.action)]} – {short(r.by)}</li>)}</ul>
    </div>
  );
}

const PAGE = 50;

function Alerts({ c, account, role, open, refresh }) {
  const [list, setList] = useState([]);
  useEffect(() => {
    (async () => {
      // читаємо частинами: один виклик на всі тривоги впирався б у ліміт газу RPC-вузла
      const n = Number(await c.alerts.alertCount());
      const all = [];
      for (let from = 0; from < n; from += PAGE) all.push(...(await c.alerts.getAlerts(from, PAGE)));
      setList(all.map((a, i) => ({ id: BigInt(i + 1), a })).reverse());
    })();
  }, [c, refresh]);
  const me = account.toLowerCase();
  const shown = list.filter(({ a }) => role.admin || role.doctor || a.patient.toLowerCase() === me);
  return (
    <div className="card">
      <h2>{role.patient ? "Мої тривоги" : "Тривоги"}</h2>
      {shown.length === 0 && <p>Тривог немає.</p>}
      <table>
        <thead><tr><th>#</th><th>Стан</th><th>Упевненість</th><th>Клас</th><th>Відповідальний</th><th>Дедлайн</th><th></th></tr></thead>
        <tbody>
          {shown.map(({ id, a }) => (
            <tr key={id} className={a.responder.toLowerCase() === me ? "mine" : ""}>
              <td>{id.toString()}</td><td>{STATE_UA[Number(a.state)]}</td><td>{(Number(a.score) / 100).toFixed(1)} %</td>
              <td>{LABELS[Number(a.label)]}</td><td><code>{short(a.responder)}</code>{a.responder.toLowerCase() === me && " (ви)"}</td>
              <td>{new Date(Number(a.deadline) * 1000).toLocaleTimeString("uk-UA")}</td>
              <td><button onClick={() => open(id)}>Деталі</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Audit({ c, refresh }) {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    (async () => {
      const names = ["AlertRaised", "AlertAcknowledged", "AlertEscalated", "AlertReassigned", "AlertClosed", "ModelRegistered", "OracleReplaced"];
      const evs = (await Promise.all(names.map((n) => queryEvents(c.alerts, c.alerts.filters[n]())))).flat();
      const blocks = {};
      for (const e of evs) blocks[e.blockNumber] ??= (await e.getBlock()).timestamp;
      evs.sort((x, y) => x.blockNumber - y.blockNumber || x.index - y.index);
      setRows(evs.map((e) => ({ e, t: blocks[e.blockNumber] })));
    })();
  }, [c, refresh]);
  const describe = ({ fragment: f, args: a }) => ({
    AlertRaised: [`#${a.id}`, `оракул: score ${(Number(a.score) / 100).toFixed(1)} %, клас ${a.label}`, short(a.modelVersion, 8)],
    AlertAcknowledged: [`#${a.id}`, `підтвердив ${short(a.by)}`, ""],
    AlertEscalated: [`#${a.id}`, `${short(a.from)} → ${short(a.to)}`, ""],
    AlertReassigned: [`#${a.id}`, `адміністратор: ${short(a.from)} → ${short(a.to)}`, ""],
    AlertClosed: [`#${a.id}`, `${STATE_UA[Number(a.state)]} (${short(a.by)})`, ""],
    ModelRegistered: ["", `модель «${a.name}»`, short(a.version, 8)],
    OracleReplaced: ["", `${short(a.oldOracle)} → ${short(a.newOracle)}`, ""],
  })[f.name];
  return (
    <div className="card">
      <h2>Аудит: історія рішень і реакцій, прочитана з блокчейну</h2>
      <table>
        <thead><tr><th>Час блоку</th><th>Подія</th><th>Тривога</th><th>Деталі</th><th>Версія моделі</th><th>Транзакція</th></tr></thead>
        <tbody>{rows.map(({ e, t }, i) => {
          const [id, txt, ver] = describe(e);
          return <tr key={i}><td>{new Date(Number(t) * 1000).toLocaleString("uk-UA")}</td><td>{e.fragment.name}</td><td>{id}</td><td>{txt}</td><td><code>{ver}</code></td><td><code>{short(e.transactionHash, 8)}</code></td></tr>;
        })}</tbody>
      </table>
    </div>
  );
}

function Patient({ c, account, run, refresh }) {
  const [doctor, setDoctor] = useState(D.doctor || "");
  const [has, setHas] = useState(null);
  const [file, setFile] = useState(null);
  useEffect(() => { if (doctor) c.careLog.hasAccess(account, doctor).then(setHas).catch(() => setHas(null)); }, [c, account, doctor, refresh]);
  const verify = async (f) => {
    const h = sha256Bytes(new Uint8Array(await f.arrayBuffer()));
    const [exists, patient, at] = await c.careLog.verifyRecord(h);
    setFile({ name: f.name, h, exists, patient, at });
  };
  return (
    <div className="card">
      <h2>Згода на доступ до моїх записів</h2>
      <div className="row">
        <input value={doctor} onChange={(e) => setDoctor(e.target.value)} placeholder="Адреса лікаря" size={46} />
        <span>{has === null ? "" : has ? "✔ лікар має доступ" : "✖ доступу немає"}</span>
      </div>
      <div className="row">
        <button className="primary" onClick={() => run("Надати згоду", () => c.careLog.grantConsent(doctor))}>Надати згоду</button>
        <button onClick={() => run("Відкликати згоду", () => c.careLog.revokeConsent(doctor))}>Відкликати згоду</button>
      </div>
      <h2>Перевірка цілісності файлу ЕКГ</h2>
      <input type="file" accept=".json" onChange={(e) => e.target.files[0] && verify(e.target.files[0])} />
      {file && <p className={file.exists ? "ok" : "bad"}>{file.name}: SHA-256 {short(file.h, 10)} – {file.exists ? `запис знайдено в ланцюгу (${new Date(Number(file.at) * 1000).toLocaleString("uk-UA")})` : "у ланцюгу такого запису немає, файл змінено"}</p>}
    </div>
  );
}

function Admin({ c, run, refresh }) {
  const [status, setStatus] = useState(null);
  const [models, setModels] = useState([]);
  const [paused, setPaused] = useState(false);
  const [t, setT] = useState([]);
  useEffect(() => {
    (async () => {
      setStatus(await (await fetch(`${API}/oracle/status`)).json().catch(() => null));
      const vs = await c.alerts.modelVersions();
      setModels(await Promise.all(vs.map(async (v) => ({ v, m: await c.alerts.getModel(v) }))));
      setPaused(await c.alerts.paused());
      setT([await c.alerts.ackTimeout(), await c.alerts.escalationTimeout()]);
    })();
  }, [c, refresh]);
  return (
    <div className="card">
      <h2>Адміністрування</h2>
      <h3>Сервіс-оракул</h3>
      {status ? <p>{status.alive ? "✔ працює" : "✖ не відповідає"} · адреса <code>{short(status.address)}</code> · модель {status.model?.name} · черга: {JSON.stringify(status.queue)}</p> : <p>API недоступний</p>}
      <h3>Версії моделі в реєстрі</h3>
      <table><thead><tr><th>Хеш файлу (версія)</th><th>Назва</th><th>Зареєстровано</th><th>Активна</th></tr></thead>
        <tbody>{models.map(({ v, m }) => <tr key={v}><td><code>{short(v, 12)}</code></td><td>{m.name}</td><td>{new Date(Number(m.registeredAt) * 1000).toLocaleString("uk-UA")}</td><td>{m.active ? "так" : "ні"}</td></tr>)}</tbody></table>
      <h3>Параметри</h3>
      <p>Час на підтвердження: {t[0]?.toString()} с · на розгляд після ескалації: {t[1]?.toString()} с · {paused ? "система ЗУПИНЕНА" : "система працює"}</p>
      <div className="row">
        {paused ? <button onClick={() => run("Зняти аварійну зупинку", () => c.alerts.unpause())}>Зняти зупинку</button>
                : <button className="danger" onClick={() => run("Аварійна зупинка", () => c.alerts.pause())}>Аварійна зупинка</button>}
      </div>
    </div>
  );
}

export default function App() {
  const [w, setW] = useState(null);
  const [role, setRole] = useState(null);
  const [tab, setTab] = useState("alerts");
  const [open, setOpen] = useState(null);
  const [txs, setTxs] = useState([]);
  const [err, setErr] = useState(null);
  const [refresh, setRefresh] = useState(0);
  const c = useMemo(() => (w ? contracts(w.signer) : null), [w]);

  const doConnect = async () => {
    try {
      setErr(null);
      const x = await connect();
      const signer = await x.provider.getSigner();
      setW({ ...x, signer });
      if (x.chainId === CHAIN_ID) setRole(await loadRoles(contracts(signer), x.account));
    } catch (e) { setErr(explainError(e)); }
  };
  useEffect(() => {
    if (!window.ethereum?.on) return;
    const h = () => doConnect();
    window.ethereum.on("accountsChanged", h);
    window.ethereum.on("chainChanged", h);
    return () => { window.ethereum.removeListener?.("accountsChanged", h); window.ethereum.removeListener?.("chainChanged", h); };
  }, []);

  const run = async (label, fn, after) => {
    const id = Date.now();
    const upd = (p) => setTxs((l) => l.map((t) => (t.id === id ? { ...t, ...p } : t)));
    setTxs((l) => [{ id, label, status: "pending" }, ...l].slice(0, 6));
    try {
      const tx = await fn();
      upd({ hash: tx.hash });
      const r = await tx.wait();
      upd({ status: "ok", block: r.blockNumber });
      setRefresh((x) => x + 1);
      after && after();
    } catch (e) { upd({ status: "error", error: explainError(e) }); }
  };

  const roleName = role && [role.admin && "адміністратор", role.doctor && !role.duty && "лікар", role.duty && "черговий лікар",
    role.patient && "пацієнт", role.oracle && "оракул"].filter(Boolean).join(", ");
  const tabs = role ? [
    ["alerts", role.patient ? "Мої тривоги" : "Тривоги"],
    (role.doctor || role.admin) && ["audit", "Аудит"],
    role.patient && ["patient", "Згоди і цілісність"],
    role.admin && ["admin", "Адміністрування"],
  ].filter(Boolean) : [];

  return (
    <div className="app">
      <header>
        <h1>Моніторинг пацієнтів</h1>
        <span className="net">мережа: {NETWORK}</span>
        {w ? <span className="acct"><code>{short(w.account)}</code> · {roleName || "без ролі"}</span>
           : <button className="primary" onClick={doConnect}>Підключити гаманець</button>}
      </header>
      {err && <div className="err banner">{err}</div>}
      {w && w.chainId !== CHAIN_ID && (
        <div className="err banner">Гаманець підключено до мережі {w.chainId}, а система працює в {NETWORK} ({CHAIN_ID}).
          <button onClick={async () => { await switchNetwork(); doConnect(); }}>Перемкнути мережу</button></div>
      )}
      {role && (
        <>
          <nav>{tabs.map(([k, t]) => <button key={k} className={tab === k && !open ? "active" : ""} onClick={() => { setTab(k); setOpen(null); }}>{t}</button>)}</nav>
          <div className="txs">{txs.map((t) => <Tx key={t.id} t={t} />)}</div>
          {open ? <><button onClick={() => setOpen(null)}>← до списку</button><Decision id={open} c={c} account={w.account} role={role} run={run} refresh={refresh} /></>
            : tab === "alerts" ? <Alerts c={c} account={w.account} role={role} open={setOpen} refresh={refresh} />
            : tab === "audit" ? <Audit c={c} refresh={refresh} />
            : tab === "patient" ? <Patient c={c} account={w.account} run={run} refresh={refresh} />
            : <Admin c={c} run={run} refresh={refresh} />}
        </>
      )}
      {w && role && !roleName && <div className="card">Цей обліковий запис не має ролі в системі. Перегляд тривог недоступний.</div>}
    </div>
  );
}
