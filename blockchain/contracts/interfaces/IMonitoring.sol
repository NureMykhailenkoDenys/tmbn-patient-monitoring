// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @title Інтерфейси взаємодії контрактів системи моніторингу пацієнтів
interface IDeviceRegistry {
    /// @notice Повертає пацієнта, до якого прив'язано пристрій, і чи пристрій активний
    function deviceInfo(bytes32 deviceId) external view returns (address patient, bool active);

    /// @notice Лікар, закріплений за пацієнтом (нульова адреса, якщо не призначено)
    function doctorOf(address patient) external view returns (address);

    /// @notice Черговий лікар за круговою чергою; `skip` – лікар, якого треба оминути
    function pickDutyDoctor(uint256 seed, address skip) external view returns (address);

    /// @notice Чи має адреса роль лікаря
    function isDoctor(address account) external view returns (bool);
}

interface ICareLog {
    /// @notice Чи зареєстровано запис із таким хешем даних
    function recordPatient(bytes32 dataHash) external view returns (address);

    /// @notice Тимчасовий доступ лікаря до даних пацієнта під час тривоги
    function grantEmergencyAccess(address patient, address doctor, uint64 until) external;

    /// @notice Запис реакції лікаря на тривогу в журнал
    function logReaction(uint256 alertId, address by, uint8 action) external;

    /// @notice Передає роль оракула новій адресі разом із заміною в контракті тривог
    function replaceOracle(address oldOracle, address newOracle) external;
}
