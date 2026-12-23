// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ICreatorRegistry} from "./interfaces/ICrowd.sol";

/// @title Реєстр авторів кампаній
/// @notice Автор подає заявку, верифікатор її схвалює або блокує автора.
contract CreatorRegistry is AccessControl, ICreatorRegistry {
    bytes32 public constant VERIFIER_ROLE = keccak256("VERIFIER_ROLE");

    enum Status { None, Pending, Approved, Banned }

    struct Creator {
        Status status;      // 1 байт  }
        uint64 appliedAt;   // 8 байт  } один слот; ім'я – лише в події CreatorApplied
    }

    mapping(address => Creator) private _creators;
    address[] private _list;

    event CreatorApplied(address indexed creator, string name);
    event CreatorApproved(address indexed creator, address indexed by);
    event CreatorBanned(address indexed creator, address indexed by);

    error AlreadyApplied(address creator);
    error NotPending(address creator);
    error UnknownCreator(address creator);
    error EmptyName();

    /// @param admin адміністратор платформи (отримує також роль верифікатора)
    constructor(address admin) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(VERIFIER_ROLE, admin);
    }

    /// @notice Подати заявку на статус автора кампаній
    /// @param name публічне ім'я автора
    function applyAsCreator(string calldata name) external {
        if (bytes(name).length == 0) revert EmptyName();
        if (_creators[msg.sender].status != Status.None) revert AlreadyApplied(msg.sender);
        _creators[msg.sender] = Creator(Status.Pending, uint64(block.timestamp));
        _list.push(msg.sender);
        emit CreatorApplied(msg.sender, name);
    }

    /// @notice Схвалити заявку автора
    function approve(address creator) external onlyRole(VERIFIER_ROLE) {
        if (_creators[creator].status != Status.Pending) revert NotPending(creator);
        _creators[creator].status = Status.Approved;
        emit CreatorApproved(creator, msg.sender);
    }

    /// @notice Заблокувати автора: нові кампанії він створювати не зможе
    function ban(address creator) external onlyRole(VERIFIER_ROLE) {
        if (_creators[creator].status == Status.None) revert UnknownCreator(creator);
        _creators[creator].status = Status.Banned;
        emit CreatorBanned(creator, msg.sender);
    }

    /// @inheritdoc ICreatorRegistry
    function isCreator(address account) external view returns (bool) {
        return _creators[account].status == Status.Approved;
    }

    /// @notice Дані автора
    function creatorOf(address account) external view returns (Creator memory) {
        return _creators[account];
    }

    /// @notice Автори частинами (offset, limit), щоб не впиратися в ліміт газу на читання
    function creators(uint256 offset, uint256 limit) external view returns (address[] memory page) {
        uint256 n = _list.length;
        if (offset >= n) return new address[](0);
        uint256 end = offset + limit > n ? n : offset + limit;
        page = new address[](end - offset);
        for (uint256 i = offset; i < end; ++i) page[i - offset] = _list[i];
    }
}
