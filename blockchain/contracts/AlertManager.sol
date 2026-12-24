// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {IDeviceRegistry, ICareLog} from "./interfaces/IMonitoring.sol";

/// @title Тривоги як скінченний автомат з ескалацією за таймером
/// @notice Оракул фіксує рішення моделі разом із версією моделі та хешем вхідних даних.
///         Якщо відповідальний лікар не підтвердив тривогу до дедлайну, будь-хто може
///         передати її черговому лікарю.
contract AlertManager is AccessControl, Pausable {
    bytes32 public constant ORACLE_ROLE = keccak256("ORACLE_ROLE");

    enum State { None, Raised, Acknowledged, Escalated, Resolved, FalseAlarm }

    struct Alert {
        bytes32 deviceId;
        bytes32 modelVersion;   // SHA-256 файлу моделі
        bytes32 inputHash;      // SHA-256 вікна ЕКГ, на якому ухвалено рішення
        bytes32 noteHash;       // хеш висновку лікаря (поза ланцюгом)
        address patient;        // 20 байт }
        uint40 raisedAt;        // 5 байт  }
        uint16 score;           // 2 байти } один слот (30 байт):
        uint8 label;            // 1 байт  } ймовірність у базисних пунктах 0..10000,
        uint8 escalations;      // 1 байт  } клас за AAMI: 1 = S, 2 = V, 3 = F
        State state;            // 1 байт  }
        address responder;      // 20 байт }
        uint64 deadline;        // 8 байт  } слот
    }

    struct Model {
        string name;
        uint64 registeredAt;
        bool active;
    }

    uint8 public constant MAX_ESCALATIONS = 3;
    uint64 public constant MIN_TIMEOUT = 30;
    uint64 public constant MAX_TIMEOUT = 1 days;

    IDeviceRegistry public immutable registry;
    ICareLog public immutable careLog;

    uint64 public ackTimeout;
    uint64 public escalationTimeout;
    uint256 private _count;

    mapping(uint256 => Alert) private _alerts;
    mapping(bytes32 => uint256) public alertByInput;   // захист від повторного запису рішення
    mapping(bytes32 => Model) private _models;
    bytes32[] private _modelList;

    event ModelRegistered(bytes32 indexed version, string name);
    event ModelDeactivated(bytes32 indexed version);
    event AlertRaised(uint256 indexed id, bytes32 indexed deviceId, address indexed responder,
                      uint16 score, uint8 label, bytes32 modelVersion, bytes32 inputHash, uint64 deadline);
    event AlertAcknowledged(uint256 indexed id, address indexed by);
    event AlertEscalated(uint256 indexed id, address indexed from, address indexed to, uint64 deadline);
    event AlertReassigned(uint256 indexed id, address indexed from, address indexed to, uint64 deadline);
    event AlertClosed(uint256 indexed id, address indexed by, State state, bytes32 noteHash);
    event OracleReplaced(address indexed oldOracle, address indexed newOracle);
    event TimeoutsChanged(uint64 ackTimeout, uint64 escalationTimeout);

    error ZeroAddress();
    error InvalidScore(uint16 score);
    error InvalidLabel(uint8 label);
    error UnknownDevice(bytes32 deviceId);
    error DeviceInactive(bytes32 deviceId);
    error UnknownModel(bytes32 version);
    error ModelExists(bytes32 version);
    error UnknownRecord(bytes32 inputHash);
    error DuplicateDecision(bytes32 inputHash, uint256 alertId);
    error UnknownAlert(uint256 id);
    error InvalidTransition(uint256 id, State from, State to);
    error NotResponder(uint256 id, address caller);
    error DeadlinePassed(uint256 id, uint64 deadline);
    error DeadlineNotReached(uint256 id, uint64 deadline);
    error EscalationLimit(uint256 id);
    error EscalationAvailable(uint256 id);
    error NotADoctor(address account);
    error InvalidTimeout(uint64 value);
    error NotOracle(address account);

    /// @param admin адміністратор клініки
    /// @param registry_ реєстр пристроїв
    /// @param careLog_ журнал записів і реакцій
    /// @param ackTimeout_ секунд на підтвердження тривоги
    /// @param escTimeout_ секунд на розгляд після ескалації
    constructor(address admin, IDeviceRegistry registry_, ICareLog careLog_, uint64 ackTimeout_, uint64 escTimeout_) {
        if (admin == address(0) || address(registry_) == address(0) || address(careLog_) == address(0)) {
            revert ZeroAddress();
        }
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        registry = registry_;
        careLog = careLog_;
        _setTimeouts(ackTimeout_, escTimeout_);
    }

    // ---------- моделі ----------

    /// @notice Реєструє версію моделі; ідентифікатором є SHA-256 файлу моделі
    function registerModel(bytes32 version, string calldata name) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (_models[version].registeredAt != 0) revert ModelExists(version);
        _models[version] = Model(name, uint64(block.timestamp), true);
        _modelList.push(version);
        emit ModelRegistered(version, name);
    }

    /// @notice Знімає версію моделі з експлуатації; нові рішення від неї не приймаються
    function deactivateModel(bytes32 version) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (!_models[version].active) revert UnknownModel(version);
        _models[version].active = false;
        emit ModelDeactivated(version);
    }

    // ---------- оракул ----------

    /// @notice Рішення моделі: аномалію виявлено, створюється тривога
    /// @param deviceId пристрій, з якого надійшло вікно ЕКГ
    /// @param score упевненість моделі в базисних пунктах (0..10000)
    /// @param label клас аномалії (1 = S, 2 = V, 3 = F)
    /// @param modelVersion SHA-256 файлу моделі
    /// @param inputHash SHA-256 вікна ЕКГ; запис має бути заздалегідь збережений у CareLog
    /// @return id номер тривоги
    function raiseAlert(bytes32 deviceId, uint16 score, uint8 label, bytes32 modelVersion, bytes32 inputHash)
        external onlyRole(ORACLE_ROLE) whenNotPaused returns (uint256 id)
    {
        if (score > 10000) revert InvalidScore(score);
        if (label == 0 || label > 3) revert InvalidLabel(label);
        if (!_models[modelVersion].active) revert UnknownModel(modelVersion);
        uint256 existing = alertByInput[inputHash];
        if (existing != 0) revert DuplicateDecision(inputHash, existing);

        (address patient, bool active) = registry.deviceInfo(deviceId);
        if (patient == address(0)) revert UnknownDevice(deviceId);
        if (!active) revert DeviceInactive(deviceId);
        if (careLog.recordPatient(inputHash) != patient) revert UnknownRecord(inputHash);

        address responder = registry.doctorOf(patient);
        if (responder == address(0)) responder = registry.pickDutyDoctor(block.number, address(0));

        unchecked { id = ++_count; }
        uint64 deadline = uint64(block.timestamp) + ackTimeout;
        Alert storage a = _alerts[id];
        a.deviceId = deviceId;
        a.modelVersion = modelVersion;
        a.inputHash = inputHash;
        a.patient = patient;
        a.raisedAt = uint40(block.timestamp);
        a.score = score;
        a.label = label;
        a.state = State.Raised;
        a.responder = responder;
        a.deadline = deadline;
        alertByInput[inputHash] = id;

        // призначення відповідального фіксується подією AlertRaised, окремий запис у журнал не потрібен
        emit AlertRaised(id, deviceId, responder, score, label, modelVersion, inputHash, deadline);
    }

    // ---------- переходи стану ----------

    /// @notice Відповідальний лікар підтверджує, що взяв тривогу в роботу
    function acknowledge(uint256 id) external whenNotPaused {
        Alert storage a = _get(id);
        State s = a.state;
        if (s != State.Raised && s != State.Escalated) revert InvalidTransition(id, s, State.Acknowledged);
        if (msg.sender != a.responder) revert NotResponder(id, msg.sender);
        if (block.timestamp > a.deadline) revert DeadlinePassed(id, a.deadline);
        a.state = State.Acknowledged;
        careLog.logReaction(id, msg.sender, 2);
        emit AlertAcknowledged(id, msg.sender);
    }

    /// @notice Передає непідтверджену тривогу черговому лікарю; викликати може будь-хто після дедлайну
    function escalate(uint256 id) external whenNotPaused {
        Alert storage a = _get(id);
        State s = a.state;
        if (s != State.Raised && s != State.Escalated) revert InvalidTransition(id, s, State.Escalated);
        if (block.timestamp <= a.deadline) revert DeadlineNotReached(id, a.deadline);
        if (a.escalations >= MAX_ESCALATIONS) revert EscalationLimit(id);

        address from = a.responder;
        address to = registry.pickDutyDoctor(id + a.escalations, from);
        uint64 deadline = uint64(block.timestamp) + escalationTimeout;
        a.responder = to;
        a.deadline = deadline;
        unchecked { a.escalations += 1; }
        a.state = State.Escalated;

        // черговий отримує доступ до даних пацієнта на час розгляду тривоги
        careLog.grantEmergencyAccess(a.patient, to, deadline + escalationTimeout);
        careLog.logReaction(id, to, 3);
        emit AlertEscalated(id, from, to, deadline);
    }

    /// @notice Адміністратор вручну призначає лікаря, коли всі автоматичні ескалації вичерпано
    /// @dev Без цієї функції тривога після останнього дедлайну лишалася б відкритою назавжди.
    ///      Адміністратор не закриває тривогу сам: рішення про неї ухвалює лише лікар.
    /// @param id номер тривоги
    /// @param doctor лікар, який має роль DOCTOR_ROLE у реєстрі
    function reassign(uint256 id, address doctor) external onlyRole(DEFAULT_ADMIN_ROLE) whenNotPaused {
        Alert storage a = _get(id);
        if (a.state != State.Escalated) revert InvalidTransition(id, a.state, State.Escalated);
        if (a.escalations < MAX_ESCALATIONS) revert EscalationAvailable(id);
        if (block.timestamp <= a.deadline) revert DeadlineNotReached(id, a.deadline);
        if (!registry.isDoctor(doctor)) revert NotADoctor(doctor);

        address from = a.responder;
        uint64 deadline = uint64(block.timestamp) + escalationTimeout;
        a.responder = doctor;
        a.deadline = deadline;

        careLog.grantEmergencyAccess(a.patient, doctor, deadline + escalationTimeout);
        careLog.logReaction(id, doctor, 1);
        emit AlertReassigned(id, from, doctor, deadline);
    }

    /// @notice Закриває підтверджену тривогу: аномалію підтверджено або хибна тривога
    /// @param confirmed true – аномалія справжня, false – хибна тривога (помилка моделі)
    /// @param noteHash хеш висновку лікаря
    function resolve(uint256 id, bool confirmed, bytes32 noteHash) external whenNotPaused {
        Alert storage a = _get(id);
        State to = confirmed ? State.Resolved : State.FalseAlarm;
        if (a.state != State.Acknowledged) revert InvalidTransition(id, a.state, to);
        if (msg.sender != a.responder) revert NotResponder(id, msg.sender);
        a.state = to;
        a.noteHash = noteHash;
        careLog.logReaction(id, msg.sender, confirmed ? 4 : 5);
        emit AlertClosed(id, msg.sender, to, noteHash);
    }

    // ---------- адміністрування ----------

    /// @notice Процедура заміни оракула: стара адреса втрачає роль, нова отримує
    ///         в обох контрактах – тут (raiseAlert) і в CareLog (storeRecord)
    function replaceOracle(address oldOracle, address newOracle) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (newOracle == address(0)) revert ZeroAddress();
        if (!hasRole(ORACLE_ROLE, oldOracle)) revert NotOracle(oldOracle);
        _revokeRole(ORACLE_ROLE, oldOracle);
        _grantRole(ORACLE_ROLE, newOracle);
        careLog.replaceOracle(oldOracle, newOracle);
        emit OracleReplaced(oldOracle, newOracle);
    }

    /// @notice Змінює час на підтвердження тривоги та на розгляд після ескалації
    function setTimeouts(uint64 ackTimeout_, uint64 escTimeout_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _setTimeouts(ackTimeout_, escTimeout_);
    }

    /// @notice Аварійна зупинка: блокує нові тривоги та переходи стану
    function pause() external onlyRole(DEFAULT_ADMIN_ROLE) { _pause(); }

    /// @notice Зняття аварійної зупинки
    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) { _unpause(); }

    // ---------- читання ----------

    /// @notice Дані тривоги
    function getAlert(uint256 id) external view returns (Alert memory) {
        if (id == 0 || id > _count) revert UnknownAlert(id);
        return _alerts[id];
    }

    /// @notice Тривоги частинами, щоб не впиратися в ліміт газу на читання
    function getAlerts(uint256 offset, uint256 limit) external view returns (Alert[] memory page) {
        if (offset >= _count) return new Alert[](0);
        uint256 end = offset + limit > _count ? _count : offset + limit;
        page = new Alert[](end - offset);
        for (uint256 i = offset; i < end; ++i) page[i - offset] = _alerts[i + 1];
    }

    /// @notice Кількість створених тривог
    function alertCount() external view returns (uint256) { return _count; }

    /// @notice Дані версії моделі
    function getModel(bytes32 version) external view returns (Model memory) { return _models[version]; }

    /// @notice Усі зареєстровані версії моделі
    function modelVersions() external view returns (bytes32[] memory) { return _modelList; }

    // ---------- внутрішні ----------

    function _get(uint256 id) private view returns (Alert storage a) {
        a = _alerts[id];
        if (a.state == State.None) revert UnknownAlert(id);
    }

    function _setTimeouts(uint64 ack, uint64 esc) private {
        if (ack < MIN_TIMEOUT || ack > MAX_TIMEOUT) revert InvalidTimeout(ack);
        if (esc < MIN_TIMEOUT || esc > MAX_TIMEOUT) revert InvalidTimeout(esc);
        ackTimeout = ack;
        escalationTimeout = esc;
        emit TimeoutsChanged(ack, esc);
    }
}
