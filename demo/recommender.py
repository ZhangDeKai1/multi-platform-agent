"""
方案生成模块 - 基于匹配结果生成可执行的代发/囤货方案
"""
from typing import List, Dict, Optional
from datetime import datetime
from models import MatchResult, Product, Recommendation, ActionPlan, ActionStrategy, RiskLevel

# 囤货门槛(更严格)
STOCKPILE_CRITERIA = {
    "margin_min": 30.0,        # 毛利率 ≥ 30%
    "sales_7d_min": 50,        # 7日销量 ≥ 50
    "shop_rating_min": 4.7,    # 店铺评分 ≥ 4.7
    "shop_days_min": 365,      # 开店天数 ≥ 365
}

# 代发货门槛(相对宽松)
DROPSHIP_CRITERIA = {
    "margin_min": 25.0,        # 毛利率 ≥ 25%
    "sales_7d_min": 10,        # 7日销量 ≥ 10
    "shop_rating_min": 4.5,    # 店铺评分 ≥ 4.5
    "shop_days_min": 180,      # 开店天数 ≥ 180
}

# 关键指标计算参数
CROSS_PLATFORM_DECAY = 0.6      # 跨平台销量折损系数
STOCKPILE_TURNOVER_DAYS = 7     # 囤货首批按 7 天周转
SHIPPING_COST_DEFAULT = 8.0     # 默认运费估算(元)


def estimate_daily_sales(target_sales_7d: int) -> float:
    """
    预期日销 = 目标端 7 日日均 × 跨平台折损系数
    """
    return (target_sales_7d / 7) * CROSS_PLATFORM_DECAY


def suggested_batch_qty(daily_sales: float) -> int:
    """
    囤货首批量 = 预期日销 × 周转天数,向上取整
    """
    import math
    return math.ceil(daily_sales * STOCKPILE_TURNOVER_DAYS)


def payback_days(batch_qty: int, buy_price: float, per_unit_profit: float, daily_sales: float) -> Optional[int]:
    """
    回本周期 = 首批投入 / (预期日销 × 单件毛利)
    """
    if daily_sales <= 0 or per_unit_profit <= 0:
        return None
    import math
    batch_cost = batch_qty * buy_price
    return math.ceil(batch_cost / (daily_sales * per_unit_profit))


def generate_recommendation(
    match: MatchResult,
    source_product: Product,
    target_product: Product,
    margin_threshold: float = 25.0,
    score_threshold: float = 0.85
) -> Optional[Recommendation]:
    """
    基于匹配结果生成可执行方案

    Args:
        match: 匹配结果
        source_product: 源商品(销售端)
        target_product: 目标商品(采购端)
        margin_threshold: 毛利率阈值(用于策略分配)
        score_threshold: 匹配分阈值

    决策逻辑:
    1. 毛利率 >= margin_threshold + 5% 且满足囤货条件 → 囤货方案
    2. 毛利率 >= margin_threshold 且满足代发条件 → 代发方案
    3. 否则返回 None(不推荐)
    """
    # 前置条件:必须是低风险 + LLM 确认同款
    if match.risk_level.value != "低":
        return None
    if match.llm_verdict != "是":
        return None
    if match.profit_margin is None:
        return None

    margin = match.profit_margin
    sales_7d = target_product.sales_7d
    shop_rating = target_product.shop_rating
    shop_days = target_product.shop_open_days

    # 计算单件毛利(元)
    per_unit_profit = (source_product.price - target_product.price) * (margin / 100)

    # 计算预期日销
    daily_sales = estimate_daily_sales(sales_7d)

    # 囤货门槛:毛利率比阈值高 5% 以上,且店铺/销量条件更严格
    stockpile_margin_min = margin_threshold + 5.0
    stockpile_sales_min = 50
    stockpile_rating_min = 4.7
    stockpile_days_min = 365

    # 代发货门槛:达到阈值即可,条件相对宽松
    dropship_margin_min = margin_threshold
    dropship_sales_min = 10
    dropship_rating_min = 4.5
    dropship_days_min = 180

    # 尝试囤货方案
    if (margin >= stockpile_margin_min and
        sales_7d >= stockpile_sales_min and
        shop_rating >= stockpile_rating_min and
        shop_days >= stockpile_days_min):

        batch_qty = suggested_batch_qty(daily_sales)
        batch_cost = batch_qty * target_product.price
        payback = payback_days(batch_qty, target_product.price, per_unit_profit, daily_sales)

        reason_parts = [
            f"利润率高({margin:.1f}%≥{stockpile_margin_min:.1f}%)",
            f"销量稳定(7日{sales_7d}件≥{stockpile_sales_min})",
            f"店铺可靠({shop_rating}分,{shop_days}天老店)"
        ]

        plan = ActionPlan(
            strategy=ActionStrategy.STOCKPILE,
            reason="、".join(reason_parts),
            suggested_batch_qty=batch_qty,
            estimated_daily_sales=round(daily_sales, 1),
            payback_days=payback,
            estimated_batch_cost=round(batch_cost, 2),
            per_unit_profit=round(per_unit_profit, 2)
        )

        return Recommendation(
            match=match,
            source_product=source_product,
            target_product=target_product,
            action_plan=plan,
            generated_at=datetime.now().isoformat()
        )

    # 尝试代发方案
    if (margin >= dropship_margin_min and
        sales_7d >= dropship_sales_min and
        shop_rating >= dropship_rating_min and
        shop_days >= dropship_days_min):

        reason_parts = [
            f"利润率合格({margin:.1f}%≥{dropship_margin_min:.1f}%)",
            f"销量达标(7日{sales_7d}件≥{dropship_sales_min})",
            f"店铺合格({shop_rating}分,{shop_days}天)"
        ]

        plan = ActionPlan(
            strategy=ActionStrategy.DROPSHIP,
            reason="、".join(reason_parts),
            suggested_batch_qty=None,  # 代发不需要囤货
            estimated_daily_sales=round(daily_sales, 1),
            payback_days=None,  # 代发无回本周期概念
            estimated_batch_cost=None,
            per_unit_profit=round(per_unit_profit, 2)
        )

        return Recommendation(
            match=match,
            source_product=source_product,
            target_product=target_product,
            action_plan=plan,
            generated_at=datetime.now().isoformat()
        )

    # 不满足任一档位
    return None


def filter_and_recommend(
    matches: List[MatchResult],
    src_map: Dict[str, Product],
    tgt_map: Dict[str, Product],
    margin_threshold: float = 25.0,
    score_threshold: float = 0.85
) -> List[Recommendation]:
    """
    批量过滤 + 生成方案

    Args:
        matches: 匹配结果列表
        src_map: 源商品 ID → Product 映射
        tgt_map: 目标商品 ID → Product 映射
        margin_threshold: 毛利率过滤阈值(%)
        score_threshold: 匹配分过滤阈值

    Returns:
        推荐方案列表,按毛利率降序
    """
    recommendations = []

    for match in matches:
        # 基础过滤
        if match.profit_margin is None or match.profit_margin < margin_threshold:
            continue
        if match.final_score < score_threshold:
            continue

        # 获取商品详情
        src_product = src_map.get(match.source_product_id)
        tgt_product = tgt_map.get(match.target_product_id)

        if not src_product or not tgt_product:
            continue

        # 生成方案
        rec = generate_recommendation(
            match,
            src_product,
            tgt_product,
            margin_threshold=margin_threshold,
            score_threshold=score_threshold
        )
        if rec:
            recommendations.append(rec)

    # 按毛利率降序排序
    recommendations.sort(key=lambda r: r.match.profit_margin or 0, reverse=True)

    return recommendations
