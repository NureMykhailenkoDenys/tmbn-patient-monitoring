// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {IDeviceRegistry} from "./interfaces/IMonitoring.sol";

/// @title Реєстр носимих пристроїв, пацієнтів і лікарів
/// @notice Зберігає прив'язку пристрою до пацієнта, лікаря пацієнта і список чергових лікарів.
///         Персональні дані сюди не потрапляють: пацієнт представлений лише адресою.
contract DeviceRegistry is AccessControl, Pausable, IDeviceRegistry {
    bytes32 public constant DOCTOR_ROLE = keccak256("DOCTOR_ROLE");
    bytes32 public constant DUTY_ROLE = keccak256("DUTY_ROLE");

    struct Device {
        address patient;      // 20 байт
        bool active;          // 1 байт   } один слот
        uint64 registeredAt;  // 8 байт   }
    }

    mapping(bytes32 => Device) private _devices;
    mapping(address => address) private _doctorOf;
    address[] private _duty;
    mapping(address => uint256) private _dutyIndex; // індекс + 1, 0 – відсутній

    event DeviceRegistered(bytes32 indexed deviceId, address indexed patient);
    event DeviceDeactivated(bytes32 indexed deviceId);
    event DoctorAssigned(address indexed patient, address indexed doctor);
    event DutyDoctorAdded(address indexed doctor);
    event DutyDoctorRemoved(address indexed doctor);

    error ZeroAddress();
    error DeviceExists(bytes32 deviceId);
    error UnknownDevice(bytes32 deviceId);
    error DeviceInactive(bytes32 deviceId);
    error NotADoctor(address account);
    error AlreadyOnDuty(address doctor);
    error NotOnDuty(address doctor);
    error NoDutyDoctor();

    /// @param admin адреса адміністратора клініки
    constructor(address admin) {
        if (admin == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    /// @notice Реєструє новий пристрій і прив'язує його до пацієнта
    /// @param deviceId ідентифікатор пристрою (хеш серійного номера)
    /// @param patient адреса пацієнта
    function registerDevice(bytes32 deviceId, address patient)
        external onlyRole(DEFAULT_ADMIN_ROLE) whenNotPaused
    {
        if (patient == address(0)) revert ZeroAddress();
        if (_devices[deviceId].patient != address(0)) revert DeviceExists(deviceId);
        _devices[deviceId] = Device(patient, true, uint64(block.timestamp));
        emit DeviceRegistered(deviceId, patient);
    }

    /// @notice Виводить пристрій з експлуатації; нові тривоги від нього не приймаються
    function deactivateDevice(bytes32 deviceId) external onlyRole(DEFAULT_ADMIN_ROLE) {
        Device storage d = _devices[deviceId];
        if (d.patient == address(0)) revert UnknownDevice(deviceId);
        if (!d.active) revert DeviceInactive(deviceId);
        d.active = false;
        emit DeviceDeactivated(deviceId);
    }

    /// @notice Закріплює лікаря за пацієнтом; лікар має мати роль DOCTOR_ROLE
    function assignDoctor(address patient, address doctor)
        external onlyRole(DEFAULT_ADMIN_ROLE) whenNotPaused
    {
        if (patient == address(0)) revert ZeroAddress();
        if (!hasRole(DOCTOR_ROLE, doctor)) revert NotADoctor(doctor);
        _doctorOf[patient] = doctor;
        emit DoctorAssigned(patient, doctor);
    }

    /// @notice Додає лікаря до списку чергових
    function addDutyDoctor(address doctor) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (!hasRole(DOCTOR_ROLE, doctor)) revert NotADoctor(doctor);
        if (_dutyIndex[doctor] != 0) revert AlreadyOnDuty(doctor);
        _duty.push(doctor);
        _dutyIndex[doctor] = _duty.length;
        _grantRole(DUTY_ROLE, doctor);
        emit DutyDoctorAdded(doctor);
    }

    /// @notice Прибирає лікаря зі списку чергових (заміна останнім елементом, O(1))
    function removeDutyDoctor(address doctor) external onlyRole(DEFAULT_ADMIN_ROLE) {
        uint256 idx = _dutyIndex[doctor];
        if (idx == 0) revert NotOnDuty(doctor);
        address last = _duty[_duty.length - 1];
        _duty[idx - 1] = last;
        _dutyIndex[last] = idx;
        _duty.pop();
        delete _dutyIndex[doctor];
        _revokeRole(DUTY_ROLE, doctor);
        emit DutyDoctorRemoved(doctor);
    }

    /// @notice Аварійна зупинка реєстрації
    function pause() external onlyRole(DEFAULT_ADMIN_ROLE) { _pause(); }

    /// @notice Зняття аварійної зупинки
    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) { _unpause(); }

    /// @inheritdoc IDeviceRegistry
    function deviceInfo(bytes32 deviceId) external view returns (address patient, bool active) {
        Device storage d = _devices[deviceId];
        return (d.patient, d.active);
    }

    /// @notice Повні дані пристрою
    function getDevice(bytes32 deviceId) external view returns (Device memory) {
        return _devices[deviceId];
    }

    /// @inheritdoc IDeviceRegistry
    function doctorOf(address patient) external view returns (address) {
        return _doctorOf[patient];
    }

    /// @inheritdoc IDeviceRegistry
    function pickDutyDoctor(uint256 seed, address skip) external view returns (address) {
        uint256 n = _duty.length;
        if (n == 0) revert NoDutyDoctor();
        address d = _duty[seed % n];
        if (d == skip && n > 1) d = _duty[(seed + 1) % n];
        return d;
    }

    /// @inheritdoc IDeviceRegistry
    function isDoctor(address account) external view returns (bool) {
        return hasRole(DOCTOR_ROLE, account);
    }

    /// @notice Кількість чергових лікарів
    function dutyCount() external view returns (uint256) {
        return _duty.length;
    }
}
