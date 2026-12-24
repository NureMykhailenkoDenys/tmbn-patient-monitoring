// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ICareLog} from "./interfaces/IMonitoring.sol";

/// @title Згоди пацієнтів, записи вимірювань і журнал реакцій лікарів
/// @notice Самі сигнали ЕКГ зберігаються поза ланцюгом; тут лише SHA-256 хеш файлу.
///         Кожен доступ лікаря до даних і кожна реакція на тривогу залишають подію в журналі.
contract CareLog is AccessControl, Pausable, ICareLog {
    bytes32 public constant ORACLE_ROLE = keccak256("ORACLE_ROLE");
    bytes32 public constant ALERT_MANAGER_ROLE = keccak256("ALERT_MANAGER_ROLE");

    /// @notice Коди дій у журналі реакцій
    uint8 public constant ACTION_ASSIGNED = 1;
    uint8 public constant ACTION_ACKNOWLEDGED = 2;
    uint8 public constant ACTION_ESCALATED = 3;
    uint8 public constant ACTION_RESOLVED = 4;
    uint8 public constant ACTION_FALSE_ALARM = 5;

    struct Record {
        address patient;   // 20 байт }
        uint64 storedAt;   // 8 байт  } один слот
    }

    struct Reaction {
        address by;        // 20 байт }
        uint8 action;      // 1 байт  } один слот
        uint64 timestamp;  // 8 байт  }
    }

    mapping(address => mapping(address => bool)) private _consent;
    mapping(address => mapping(address => uint64)) private _emergencyUntil;
    mapping(bytes32 => Record) private _records;
    mapping(uint256 => Reaction[]) private _reactions;

    event ConsentGranted(address indexed patient, address indexed doctor);
    event ConsentRevoked(address indexed patient, address indexed doctor);
    event EmergencyAccessGranted(address indexed patient, address indexed doctor, uint64 until);
    event RecordStored(bytes32 indexed dataHash, address indexed patient);
    event AccessLogged(bytes32 indexed dataHash, address indexed doctor, address indexed patient, bool emergency);
    event ReactionLogged(uint256 indexed alertId, address indexed by, uint8 action);

    error ZeroAddress();
    error RecordExists(bytes32 dataHash);
    error UnknownRecord(bytes32 dataHash);
    error NoAccess(address doctor, address patient);
    error ConsentAlreadyGiven(address doctor);
    error NoConsent(address doctor);

    /// @param admin адреса адміністратора клініки
    constructor(address admin) {
        if (admin == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    // ---------- згоди ----------

    /// @notice Пацієнт дає лікарю згоду на доступ до своїх записів
    function grantConsent(address doctor) external whenNotPaused {
        if (doctor == address(0)) revert ZeroAddress();
        if (_consent[msg.sender][doctor]) revert ConsentAlreadyGiven(doctor);
        _consent[msg.sender][doctor] = true;
        emit ConsentGranted(msg.sender, doctor);
    }

    /// @notice Пацієнт відкликає згоду; наступні запити лікаря відхилятимуться
    function revokeConsent(address doctor) external {
        if (!_consent[msg.sender][doctor]) revert NoConsent(doctor);
        _consent[msg.sender][doctor] = false;
        emit ConsentRevoked(msg.sender, doctor);
    }

    /// @inheritdoc ICareLog
    function grantEmergencyAccess(address patient, address doctor, uint64 until)
        external onlyRole(ALERT_MANAGER_ROLE)
    {
        _emergencyUntil[patient][doctor] = until;
        emit EmergencyAccessGranted(patient, doctor, until);
    }

    // ---------- записи ----------

    /// @notice Оракул фіксує хеш вікна ЕКГ, збереженого поза ланцюгом
    /// @param dataHash SHA-256 вмісту файлу
    /// @param patient пацієнт, якому належить запис
    function storeRecord(bytes32 dataHash, address patient)
        external onlyRole(ORACLE_ROLE) whenNotPaused
    {
        if (patient == address(0)) revert ZeroAddress();
        if (_records[dataHash].patient != address(0)) revert RecordExists(dataHash);
        _records[dataHash] = Record(patient, uint64(block.timestamp));
        emit RecordStored(dataHash, patient);
    }

    /// @notice Лікар відкриває запис; дозволено за згодою або під час тривоги
    /// @dev Функція змінює стан лише подією, щоб кожен перегляд потрапив у журнал
    function accessRecord(bytes32 dataHash) external whenNotPaused {
        address patient = _records[dataHash].patient;
        if (patient == address(0)) revert UnknownRecord(dataHash);
        bool byConsent = _consent[patient][msg.sender];
        bool emergency = !byConsent && _emergencyUntil[patient][msg.sender] >= block.timestamp;
        if (!byConsent && !emergency) revert NoAccess(msg.sender, patient);
        emit AccessLogged(dataHash, msg.sender, patient, emergency);
    }

    /// @notice Перевірка цілісності: чи збігається хеш файлу з записом у ланцюгу
    function verifyRecord(bytes32 dataHash) external view returns (bool exists, address patient, uint64 storedAt) {
        Record storage r = _records[dataHash];
        return (r.patient != address(0), r.patient, r.storedAt);
    }

    /// @inheritdoc ICareLog
    function recordPatient(bytes32 dataHash) external view returns (address) {
        return _records[dataHash].patient;
    }

    // ---------- журнал реакцій ----------

    /// @inheritdoc ICareLog
    function logReaction(uint256 alertId, address by, uint8 action) external onlyRole(ALERT_MANAGER_ROLE) {
        _reactions[alertId].push(Reaction(by, action, uint64(block.timestamp)));
        emit ReactionLogged(alertId, by, action);
    }

    /// @notice Журнал реакцій на тривогу
    function reactionsOf(uint256 alertId) external view returns (Reaction[] memory) {
        return _reactions[alertId];
    }

    /// @notice Чи має лікар доступ до даних пацієнта зараз
    function hasAccess(address patient, address doctor) external view returns (bool) {
        return _consent[patient][doctor] || _emergencyUntil[patient][doctor] >= block.timestamp;
    }

    /// @inheritdoc ICareLog
    /// @dev Викликає лише AlertManager, тому обидва контракти змінюються в одній транзакції
    function replaceOracle(address oldOracle, address newOracle) external onlyRole(ALERT_MANAGER_ROLE) {
        _revokeRole(ORACLE_ROLE, oldOracle);
        _grantRole(ORACLE_ROLE, newOracle);
    }

    /// @notice Аварійна зупинка: блокує згоди, нові записи і доступ до записів
    function pause() external onlyRole(DEFAULT_ADMIN_ROLE) { _pause(); }

    /// @notice Зняття аварійної зупинки
    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) { _unpause(); }
}
