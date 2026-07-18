"""
风险评估模块 - 规则层
识别品牌侵权风险、价格异常、供应商资质存疑等隐患
"""
from typing import List
from models import Product, MatchResult, RiskLevel


# 品牌词黑名单（知名品牌 + 常见变体）
BRAND_BLACKLIST = [
    "华为", "HUAWEI", "HuaWei",
    "苹果", "Apple", "APPLE", "iPhone", "iphone",
    "小米", "Xiaomi", "XIAOMI",
    "耐克", "Nike", "NIKE",
    "阿迪达斯", "Adidas", "ADIDAS",
    "索尼", "Sony", "SONY",
    "戴森", "Dyson", "DYSON",
    "兰蔻", "Lancome", "LANCOME",
    "雅诗兰黛", "Estee Lauder", "ESTEELAUDER",
    "优衣库", "Uniqlo", "UNIQLO",
    "乐高", "Lego", "LEGO",
]


def contains_brand_keyword(text: str) -> List[str]:
    """检查文本中是否包含品牌关键词"""
    found = []
    text_lower = text.lower()
    for brand in BRAND_BLACKLIST:
        if brand.lower() in text_lower:
            if brand not in found:
                found.append(brand)
    return found


def assess_risk(
    match: MatchResult,
    source_product: Product,
    target_product: Product,
) -> MatchResult:
    """
    评估匹配对的风险等级
    返回填充了 risk_level 和 risk_reasons 的 MatchResult
    """
    reasons = []
    risk_score = 0

    # 规则1：价格异常偏离
    price_ratio = target_product.price / source_product.price if source_product.price > 0 else 1.0
    if price_ratio < 0.5:
        reasons.append(f"采购价仅为售价的{price_ratio*100:.0f}%，价格异常偏低，疑似假货或刷单")
        risk_score += 3
    elif price_ratio < 0.7:
        reasons.append(f"采购价为售价的{price_ratio*100:.0f}%，价差较大，需关注品质")
        risk_score += 1

    # 规则2：目标店铺评分过低
    if target_product.shop_rating < 4.0:
        reasons.append(f"目标店铺评分仅{target_product.shop_rating}，低于4.0安全线")
        risk_score += 2
    elif target_product.shop_rating < 4.5:
        reasons.append(f"目标店铺评分{target_product.shop_rating}，略低于4.5推荐线")
        risk_score += 1

    # 规则3：目标店铺开店时间短
    if target_product.shop_open_days < 90:
        reasons.append(f"目标店铺仅开店{target_product.shop_open_days}天，不足90天")
        risk_score += 2
    elif target_product.shop_open_days < 180:
        risk_score += 1

    # 规则4：品牌词检测（侵权风险）
    target_brands = contains_brand_keyword(target_product.title)
    if target_brands:
        has_auth = "授权" in target_product.description or "正品" in target_product.description
        if not has_auth:
            reasons.append(f"目标商品标题含品牌词{target_brands}，未标注授权/正品，存在侵权风险")
            risk_score += 2

    # 规则5：目标商品近7天无销量
    if target_product.sales_7d == 0:
        reasons.append("目标商品近7天无销量，可能为僵尸链接")
        risk_score += 1

    # 根据风险分确定等级
    if risk_score >= 4:
        match.risk_level = RiskLevel.HIGH
    elif risk_score >= 2:
        match.risk_level = RiskLevel.MEDIUM
    else:
        match.risk_level = RiskLevel.LOW

    match.risk_reasons = reasons
    return match
