// Підключення гаманця, контракти і зрозумілі повідомлення про помилки контрактів
import { BrowserProvider, Contract, Interface, sha256, keccak256, toUtf8Bytes } from "ethers";
import C from "./contracts.json";

export const API = import.meta.env.VITE_API || "http://127.0.0.1:8000";
export const NETWORK = C.network;
export const CHAIN_ID = C.chainId;
export const D = C.deployment;
export const STATES = ["—", "Raised", "Acknowledged", "Escalated", "Resolved", "FalseAlarm"];
export const STATE_UA = ["—", "Нова", "Підтверджена", "Ескальована", "Закрита: підтверджено", "Закрита: хибна"];
export const LABELS = ["—", "S (суправентрикулярна)", "V (шлуночкова)", "F (зливна)"];
export const ACTIONS = ["", "призначено", "підтверджено", "ескалація", "закрито", "хибна тривога"];

const MESSAGES = {
  AccessControlUnauthorizedAccount: "У вашого облікового запису немає потрібної ролі для цієї дії.",
  NotResponder: "Ви не є відповідальним за цю тривогу. Після ескалації нею займається черговий лікар.",
  DeadlinePassed: "Час на підтвердження минув – тривога має бути ескальована черговому.",
  DeadlineNotReached: "Дедлайн ще не минув, ескалація поки неможлива.",
  InvalidTransition: "Ця дія недоступна в поточному стані тривоги.",
  NoAccess: "Немає доступу: пацієнт не надав згоду, а екстрений доступ не діє.",
  UnknownRecord: "Запис з таким хешем у ланцюгу не знайдено.",
  ConsentAlreadyGiven: "Згоду цьому лікарю вже надано.",
  NoConsent: "Згоди цьому лікарю не було.",
  EnforcedPause: "Систему тимчасово зупинено адміністратором.",
  EscalationLimit: "Досягнуто ліміту ескалацій (3). Далі лікаря призначає адміністратор.",
  EscalationAvailable: "Автоматичні ескалації ще не вичерпано, ручне призначення недоступне.",
  NotADoctor: "Ця адреса не має ролі лікаря.",
  UnknownAlert: "Тривогу не знайдено.",
  ZeroAddress: "Адреса не може бути нульовою.",
};

const ifaces = Object.values(C.abi).map((a) => new Interface(a));

export function explainError(e) {
  if (e?.code === "ACTION_REJECTED" || e?.info?.error?.code === 4001) return "Транзакцію скасовано в гаманці.";
  const data = e?.data || e?.info?.error?.data || e?.error?.data;
  if (data) {
    for (const i of ifaces) {
      try {
        const p = i.parseError(typeof data === "string" ? data : data.data);
        if (p) return MESSAGES[p.name] || `Контракт відхилив транзакцію: ${p.name}`;
      } catch { /* інший контракт */ }
    }
  }
  const name = Object.keys(MESSAGES).find((k) => String(e?.message).includes(k));
  if (name) return MESSAGES[name];
  return e?.shortMessage || e?.message || String(e);
}

export async function connect() {
  if (!window.ethereum) throw new Error("Гаманець не знайдено. Встановіть MetaMask.");
  const provider = new BrowserProvider(window.ethereum);
  const [account] = await provider.send("eth_requestAccounts", []);
  const net = await provider.getNetwork();
  return { provider, account, chainId: Number(net.chainId) };
}

export async function switchNetwork() {
  const hex = "0x" + CHAIN_ID.toString(16);
  await window.ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId: hex }] });
}

export function contracts(runner) {
  return {
    registry: new Contract(D.DeviceRegistry, C.abi.DeviceRegistry, runner),
    careLog: new Contract(D.CareLog, C.abi.CareLog, runner),
    alerts: new Contract(D.AlertManager, C.abi.AlertManager, runner),
  };
}

export async function roles(c, account) {
  const [admin, doctor, duty, oracle] = await Promise.all([
    c.alerts.hasRole("0x" + "0".repeat(64), account),
    c.registry.hasRole(await c.registry.DOCTOR_ROLE(), account),
    c.registry.hasRole(await c.registry.DUTY_ROLE(), account),
    c.alerts.hasRole(await c.alerts.ORACLE_ROLE(), account),
  ]);
  const patient = (D.patient || "").toLowerCase() === account.toLowerCase();
  return { admin, doctor, duty, oracle, patient };
}

export const short = (h, n = 6) => (h ? `${h.slice(0, n + 2)}…${h.slice(-4)}` : "—");
export const txUrl = (h) => (NETWORK === "sepolia" ? `https://sepolia.etherscan.io/tx/${h}` : null);
export const sha256Bytes = (bytes) => sha256(bytes);
export const noteHash = (text) => keccak256(toUtf8Bytes(text));

// Публічні вузли обмежують діапазон eth_getLogs (publicnode – 50 000 блоків), тому читаємо частинами
// від блоку розгортання контрактів
const LOG_RANGE = 45000;
export async function queryEvents(contract, filter) {
  const latest = await contract.runner.provider.getBlockNumber();
  const out = [];
  for (let from = D.fromBlock || 0; from <= latest; from += LOG_RANGE) {
    const last = from + LOG_RANGE > latest;
    out.push(...(await contract.queryFilter(filter, from, last ? "latest" : from + LOG_RANGE - 1)));
  }
  return out;
}
