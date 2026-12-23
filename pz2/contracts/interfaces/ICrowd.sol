// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @title Інтерфейси взаємодії контрактів краудфандингу
interface ICreatorRegistry {
    /// @notice Чи може адреса створювати кампанії
    function isCreator(address account) external view returns (bool);
}

interface IRewardToken {
    /// @notice Випуск токенів винагороди (лише для контракту кампаній)
    function mint(address to, uint256 amount) external;
}
