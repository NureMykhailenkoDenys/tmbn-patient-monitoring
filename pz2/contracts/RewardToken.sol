// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {IRewardToken} from "./interfaces/ICrowd.sol";

/// @title Токен винагород для вкладників успішних кампаній (ERC-20)
contract RewardToken is ERC20, AccessControl, IRewardToken {
    bytes32 public constant MINTER_ROLE = keccak256("MINTER_ROLE");

    /// @param admin адміністратор, який видає роль MINTER контракту кампаній
    constructor(address admin) ERC20("Backer Reward", "BKR") {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    /// @inheritdoc IRewardToken
    function mint(address to, uint256 amount) external onlyRole(MINTER_ROLE) {
        _mint(to, amount);
    }
}
