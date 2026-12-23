// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {ICreatorRegistry, IRewardToken} from "./interfaces/ICrowd.sol";

/// @title Краудфандинг з поверненням коштів
/// @notice Схвалений автор створює кампанію з ціллю і дедлайном. Якщо до дедлайну зібрано не менше цілі,
///         автор забирає кошти (мінус комісія платформи), а вкладники – токени винагороди. Інакше кожен
///         вкладник сам повертає свій внесок. Усі виплати – окремими транзакціями отримувачів (pull payments).
contract Crowdfunding is AccessControl, Pausable, ReentrancyGuard {
    enum State { Active, Successful, Failed, Withdrawn }

    struct Campaign {
        address creator;      // 20 байт }
        uint64 deadline;      // 8 байт  } слот 1
        uint128 goal;         // 16 байт }
        uint128 raised;       // 16 байт } слот 2
        bool withdrawn;       // слот 3; назва кампанії зберігається лише в події CampaignCreated
    }

    uint256 public constant REWARD_PER_ETH = 100e18;  // 100 BKR за 1 ETH внеску
    uint16 public constant FEE_BPS = 200;             // комісія платформи 2 %
    uint64 public constant MIN_DURATION = 1 hours;
    uint64 public constant MAX_DURATION = 90 days;

    ICreatorRegistry public immutable registry;
    IRewardToken public immutable token;
    uint256 public feesAccrued;
    Campaign[] private _campaigns;
    mapping(uint256 => mapping(address => uint256)) public contributionOf;
    mapping(uint256 => mapping(address => bool)) public rewardClaimed;

    event CampaignCreated(uint256 indexed id, address indexed creator, uint256 goal, uint64 deadline, string title);
    event Contributed(uint256 indexed id, address indexed backer, uint256 amount);
    event Withdrawn(uint256 indexed id, address indexed creator, uint256 amount, uint256 fee);
    event Refunded(uint256 indexed id, address indexed backer, uint256 amount);
    event RewardClaimed(uint256 indexed id, address indexed backer, uint256 amount);
    event FeesWithdrawn(address indexed to, uint256 amount);

    error NotCreator(address account);
    error InvalidGoal();
    error InvalidDuration(uint64 duration);
    error UnknownCampaign(uint256 id);
    error ZeroAmount();
    error WrongState(uint256 id, State actual);
    error NotCampaignCreator(uint256 id, address caller);
    error NothingToRefund(uint256 id, address backer);
    error AlreadyClaimed(uint256 id, address backer);
    error TransferFailed();

    /// @param admin адміністратор платформи
    /// @param registry_ реєстр авторів
    /// @param token_ токен винагород
    constructor(address admin, ICreatorRegistry registry_, IRewardToken token_) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        registry = registry_;
        token = token_;
    }

    /// @notice Створити кампанію (лише схвалений автор)
    /// @param goal ціль у wei
    /// @param duration тривалість у секундах (від 1 години до 90 днів)
    /// @param title назва кампанії
    function create(uint128 goal, uint64 duration, string calldata title) external whenNotPaused returns (uint256 id) {
        if (!registry.isCreator(msg.sender)) revert NotCreator(msg.sender);
        if (goal == 0) revert InvalidGoal();
        if (duration < MIN_DURATION || duration > MAX_DURATION) revert InvalidDuration(duration);
        id = _campaigns.length;
        uint64 deadline = uint64(block.timestamp) + duration;
        _campaigns.push(Campaign(msg.sender, deadline, goal, 0, false));
        emit CampaignCreated(id, msg.sender, goal, deadline, title);
    }

    /// @notice Зробити внесок у кампанію до її дедлайну
    function contribute(uint256 id) external payable whenNotPaused {
        Campaign storage c = _get(id);
        State s = _state(c);
        if (s != State.Active) revert WrongState(id, s);
        if (msg.value == 0) revert ZeroAmount();
        c.raised += uint128(msg.value);
        contributionOf[id][msg.sender] += msg.value;
        emit Contributed(id, msg.sender, msg.value);
    }

    /// @notice Автор успішної кампанії забирає зібрані кошти мінус 2 % комісії платформи
    function withdraw(uint256 id) external nonReentrant whenNotPaused {
        Campaign storage c = _get(id);
        if (msg.sender != c.creator) revert NotCampaignCreator(id, msg.sender);
        State s = _state(c);
        if (s != State.Successful) revert WrongState(id, s);
        // перевірки -> зміна стану -> зовнішній виклик
        c.withdrawn = true;
        uint256 fee = uint256(c.raised) * FEE_BPS / 10_000;
        uint256 amount = c.raised - fee;
        feesAccrued += fee;
        emit Withdrawn(id, msg.sender, amount, fee);
        _send(msg.sender, amount);
    }

    /// @notice Вкладник провальної кампанії повертає свій внесок
    function refund(uint256 id) external nonReentrant {
        Campaign storage c = _get(id);
        State s = _state(c);
        if (s != State.Failed) revert WrongState(id, s);
        uint256 amount = contributionOf[id][msg.sender];
        if (amount == 0) revert NothingToRefund(id, msg.sender);
        contributionOf[id][msg.sender] = 0;      // спочатку обнуляємо, потім надсилаємо
        emit Refunded(id, msg.sender, amount);
        _send(msg.sender, amount);
    }

    /// @notice Вкладник успішної кампанії отримує токени винагороди: 100 BKR за 1 ETH
    function claimReward(uint256 id) external whenNotPaused {
        Campaign storage c = _get(id);
        State s = _state(c);
        if (s != State.Successful && s != State.Withdrawn) revert WrongState(id, s);
        uint256 amount = contributionOf[id][msg.sender];
        if (amount == 0) revert NothingToRefund(id, msg.sender);
        if (rewardClaimed[id][msg.sender]) revert AlreadyClaimed(id, msg.sender);
        rewardClaimed[id][msg.sender] = true;
        uint256 reward = amount * REWARD_PER_ETH / 1 ether;
        emit RewardClaimed(id, msg.sender, reward);
        token.mint(msg.sender, reward);
    }

    /// @notice Адміністратор забирає накопичену комісію платформи
    function withdrawFees(address to) external onlyRole(DEFAULT_ADMIN_ROLE) nonReentrant {
        uint256 amount = feesAccrued;
        if (amount == 0) revert ZeroAmount();
        feesAccrued = 0;
        emit FeesWithdrawn(to, amount);
        _send(to, amount);
    }

    /// @notice Аварійна зупинка: блокує нові кампанії, внески, виплати авторам і винагороди
    /// @dev Повернення коштів вкладникам навмисно залишено доступним і під час паузи
    function pause() external onlyRole(DEFAULT_ADMIN_ROLE) { _pause(); }

    /// @notice Зняття аварійної зупинки
    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) { _unpause(); }

    // ---------------- читання ----------------

    /// @notice Стан кампанії: Active до дедлайну, далі Successful / Failed, після виплати – Withdrawn
    function stateOf(uint256 id) external view returns (State) {
        return _state(_get(id));
    }

    /// @notice Дані кампанії
    function getCampaign(uint256 id) external view returns (Campaign memory) {
        return _get(id);
    }

    /// @notice Кількість кампаній
    function campaignCount() external view returns (uint256) {
        return _campaigns.length;
    }

    /// @notice Кампанії частинами, щоб читання не впиралося в ліміт газу
    function getCampaigns(uint256 offset, uint256 limit) external view returns (Campaign[] memory page) {
        uint256 n = _campaigns.length;
        if (offset >= n) return new Campaign[](0);
        uint256 end = offset + limit > n ? n : offset + limit;
        page = new Campaign[](end - offset);
        for (uint256 i = offset; i < end; ++i) page[i - offset] = _campaigns[i];
    }

    // ---------------- внутрішні ----------------

    function _get(uint256 id) private view returns (Campaign storage) {
        if (id >= _campaigns.length) revert UnknownCampaign(id);
        return _campaigns[id];
    }

    function _state(Campaign storage c) private view returns (State) {
        if (c.withdrawn) return State.Withdrawn;
        if (block.timestamp <= c.deadline) return State.Active;
        return c.raised >= c.goal ? State.Successful : State.Failed;
    }

    function _send(address to, uint256 amount) private {
        // адресат – автор, вкладник або адміністратор (див. withdraw, refund, withdrawFees)
        // slither-disable-next-line arbitrary-send-eth
        (bool ok, ) = payable(to).call{value: amount}("");
        if (!ok) revert TransferFailed();
    }
}
