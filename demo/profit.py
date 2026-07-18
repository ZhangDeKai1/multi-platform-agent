"""
利润计算模块
公式：毛利 = 售价 - 采购价 - 运费 - 平台佣金 - 推广成本
"""
from models import Product, MatchResult


# 平台佣金费率表
COMMISSION_RATES = {
    "taobao": 0.05,   # 淘宝 ~5%
    "pdd": 0.03,      # 拼多多 ~3%
    "xianyu": 0.0,    # 闲鱼 0%
}

# 默认运费估算（按类目，单位：元）
SHIPPING_COSTS = {
    "手机": 0,
    "耳机": 0,
    "运动鞋": 0,
    "男装": 0,
    "家电": 0,
    "美妆": 0,
    "玩具": 0,
    "智能穿戴": 0,
    "default": 8,
}

# 推广成本占售价比例
PROMO_RATE = 0.10


def estimate_shipping(category: str) -> float:
    """估算运费"""
    return SHIPPING_COSTS.get(category, SHIPPING_COSTS["default"])


def calculate_profit(
    match: MatchResult,
    source_product: Product,
    target_product: Product,
) -> MatchResult:
    """
    计算利润
    假设：从低价平台采购（target），在高价平台销售（source）
    售价 = 源商品价格（淘宝价）
    采购价 = 目标商品价格（拼多多价）
    """
    sell_price = match.source_price
    buy_price = match.target_price

    # 运费
    shipping = estimate_shipping(source_product.category)

    # 平台佣金（按售价计算）
    commission_rate = COMMISSION_RATES.get(source_product.platform.value, 0.05)
    commission = sell_price * commission_rate

    # 推广成本
    promo = sell_price * PROMO_RATE

    # 毛利
    gross_profit = sell_price - buy_price - shipping - commission - promo
    margin = (gross_profit / sell_price * 100) if sell_price > 0 else 0.0

    match.profit_margin = round(margin, 2)
    return match
