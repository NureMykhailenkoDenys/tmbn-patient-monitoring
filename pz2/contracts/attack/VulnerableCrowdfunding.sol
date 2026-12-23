// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @title НАВЧАЛЬНА вразлива копія повернення коштів (не розгортати!)
/// @notice refund надсилає кошти ДО обнулення внеску і не має захисту від повторного входу
contract VulnerableCrowdfunding {
    uint64 public deadline;
    uint256 public goal;
    uint256 public raised;
    mapping(address => uint256) public contributionOf;

    error NotFailed();
    error NothingToRefund();

    constructor(uint256 goal_, uint64 duration) {
        goal = goal_;
        deadline = uint64(block.timestamp) + duration;
    }

    function contribute() external payable {
        require(block.timestamp <= deadline, "closed");
        raised += msg.value;
        contributionOf[msg.sender] += msg.value;
    }

    function refund() external {
        if (block.timestamp <= deadline || raised >= goal) revert NotFailed();
        uint256 amount = contributionOf[msg.sender];
        if (amount == 0) revert NothingToRefund();
        // ВРАЗЛИВІСТЬ: зовнішній виклик до зміни стану
        (bool ok, ) = msg.sender.call{value: amount}("");
        require(ok, "send failed");
        contributionOf[msg.sender] = 0;
    }
}
