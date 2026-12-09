"""业务阈值与策略配置。所有"拍脑袋"的数字集中在这里，方便运营调参。"""
from __future__ import annotations

from pathlib import Path

# 本地开发从项目根目录的 .env 读取配置；已存在的进程环境变量优先。
# .env 已被 .gitignore 排除，密钥不要写入源码或示例文件。
PROJECT_ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)
except ImportError:  # 未安装 python-dotenv 时仍支持系统环境变量
    pass

# 安全库存：低于该值的 SKU/仓 组合进入补货预警
SAFETY_STOCK: dict[str, int] = {
    "SKU-1001": 100,
    "SKU-1002": 50,
    "SKU-1003": 200,
    "SKU-1004": 40,
    "SKU-1005": 80,
    "SKU-1006": 300,
    "SKU-1007": 120,
    "SKU-1008": 60,
    "SKU-1009": 60,
    "SKU-1010": 100,
    "SKU-1011": 150,
    "SKU-1012": 50,
}
# 未单独配置阈值的新增 SKU 使用统一安全线，避免新增商品绕过低库存预警。
DEFAULT_SAFETY_STOCK = 100

# 效期预警窗口（天）
EXPIRY_WARN_DAYS = 30
# 临期批次优先出库的强提醒窗口（天）
EXPIRY_URGENT_DAYS = 10

# 角色配额：单笔写操作的上限，超过则转人工审批
ROLE_LIMITS: dict[str, dict] = {
    "warehouse_keeper": {"qty": 100, "value": 10_000.0, "can_approve": False},
    "supervisor": {"qty": 500, "value": 50_000.0, "can_approve": True},
    "admin": {"qty": 10**9, "value": 10**12, "can_approve": True},
}
DEFAULT_ROLE = "warehouse_keeper"

# 幂等去重窗口（秒）：窗口内重复提交同一动作视为连点，返回首次结果
IDEM_WINDOW_SECONDS = 300

# 幂等缓存上限（条）：超出按 FIFO 淘汰，防止长期运行内存泄漏
IDEM_MAX_ENTRIES = 2000
# 出入库流水保留上限（条）
MOVES_MAX_ENTRIES = 5000
# 会话上限（个）：超出按 LRU 淘汰最久未活跃的会话
SESSION_MAX_ENTRIES = 256

# 允许跨仓调拨的品类（有些品类禁止跨仓调拨，例如冷链）
TRANSFER_BLOCKED_CATEGORIES: tuple[str, ...] = ()
