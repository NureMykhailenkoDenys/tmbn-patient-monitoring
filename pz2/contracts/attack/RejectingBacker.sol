// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface ICrowdfunding {
    function contribute(uint256 id) external payable;
    function refund(uint256 id) external;
}

/// @title Тестовий вкладник, який відхиляє будь-який вхідний ефір
contract RejectingBacker {
    function contribute(ICrowdfunding c, uint256 id) external payable { c.contribute{value: msg.value}(id); }
    function refund(ICrowdfunding c, uint256 id) external { c.refund(id); }
    receive() external payable { revert("no ether"); }
}
