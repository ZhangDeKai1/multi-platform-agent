"""
同款匹配模块 - 三级漏斗
粗排（向量相似度）→ 精排（规格属性对比）→ LLM 复核
"""
import os
import json
import numpy as np
from typing import List, Optional, Tuple

from models import Product, MatchResult
from embedder import embed_products, cosine_similarity_matrix


# ========== 粗排：向量检索 ==========

def coarse_rank(
    query_vec: np.ndarray,
    corpus_vecs: np.ndarray,
    top_k: int = 10,
    threshold: float = 0.3,
) -> List[Tuple[int, float]]:
    """
    向量粗排：返回 Top-K 候选及其相似度
    Returns: [(index, score), ...] 按 score 降序
    """
    scores = cosine_similarity_matrix(query_vec, corpus_vecs)
    candidates = [(int(i), float(s)) for i, s in enumerate(scores) if s >= threshold]
    candidates.sort(key=lambda x: x[1], reverse=True)
    return candidates[:top_k]


# ========== 精排：规格属性结构化对比 ==========

def spec_match_score(specs_a: dict, specs_b: dict) -> float:
    """
    规格属性匹配度：比较两个商品的规格属性
    规则：
    - 品牌必须一致（权重 0.3）
    - 型号/系列必须一致（权重 0.3）
    - 其他属性按 exact match 比例计算（权重 0.4）
    """
    if not specs_a or not specs_b:
        return 0.0

    score = 0.0
    total_weight = 0.0

    # 品牌对比（高权重）
    brand_a = specs_a.get("品牌", "")
    brand_b = specs_b.get("品牌", "")
    if brand_a and brand_b:
        total_weight += 0.3
        if brand_a.lower() == brand_b.lower():
            score += 0.3

    # 型号对比（高权重）
    model_a = specs_a.get("型号", "")
    model_b = specs_b.get("型号", "")
    if model_a and model_b:
        total_weight += 0.3
        if model_a == model_b:
            score += 0.3
        elif model_a in model_b or model_b in model_a:
            score += 0.15

    # 其他属性对比
    other_keys = set(specs_a.keys()) | set(specs_b.keys())
    other_keys -= {"品牌", "型号"}
    match_count = 0
    total_count = 0
    for key in other_keys:
        val_a = specs_a.get(key, "")
        val_b = specs_b.get(key, "")
        if val_a and val_b:
            total_count += 1
            val_a_norm = val_a.upper().replace(" ", "")
            val_b_norm = val_b.upper().replace(" ", "")
            if val_a_norm == val_b_norm:
                match_count += 1
            elif val_a_norm.replace("GB", "G") == val_b_norm.replace("GB", "G"):
                match_count += 0.8

    if total_count > 0:
        other_score = match_count / total_count
        total_weight += 0.4
        score += 0.4 * other_score

    if total_weight == 0:
        return 0.0
    return score / total_weight


# ========== LLM 复核 ==========

LLM_PROMPT_TEMPLATE = """你是一个电商商品匹配专家。请判断以下两个商品是否为同一款产品（同款不同价）。

商品A（{platform_a}）：
- 标题：{title_a}
- 价格：{price_a}元
- 规格：{specs_a}

商品B（{platform_b}）：
- 标题：{title_b}
- 价格：{price_b}元
- 规格：{specs_b}

请严格按以下JSON格式回答，不要输出其他内容：
{{"verdict": "是/否/不确定", "confidence": 0.0到1.0, "reason": "判断理由"}}"""


def _llm_verify_mock(product_a: Product, product_b: Product) -> Tuple[str, float, str]:
    """
    Mock LLM 复核：基于规格匹配度模拟 LLM 判断
    """
    spec_score = spec_match_score(product_a.specs, product_b.specs)
    if spec_score >= 0.7:
        return "是", min(0.95, spec_score + 0.1), "规格属性高度一致，判断为同款商品"
    elif spec_score >= 0.4:
        return "不确定", spec_score, "部分规格一致，需人工确认"
    else:
        return "否", 1.0 - spec_score, "规格属性差异较大，判断为不同款商品"


def _llm_verify_api(product_a: Product, product_b: Product, api_key: str) -> Tuple[str, float, str]:
    """
    调用通义千问 qwen-plus 做 LLM 复核
    """
    try:
        import dashscope
        from dashscope import Generation
    except ImportError:
        raise ImportError("需要安装 dashscope: pip install dashscope>=1.14.0")

    dashscope.api_key = api_key
    prompt = LLM_PROMPT_TEMPLATE.format(
        platform_a=product_a.platform.value,
        title_a=product_a.title,
        price_a=product_a.price,
        specs_a=product_a.get_specs_str(),
        platform_b=product_b.platform.value,
        title_b=product_b.title,
        price_b=product_b.price,
        specs_b=product_b.get_specs_str(),
    )

    try:
        resp = Generation.call(
            model="qwen-plus",
            messages=[{"role": "user", "content": prompt}],
            result_format="message",
            temperature=0.0,
            timeout=15,
        )
        if resp.status_code == 200:
            content = resp.output.choices[0].message.content.strip()
            result = json.loads(content)
            return (
                result.get("verdict", "不确定"),
                float(result.get("confidence", 0.5)),
                result.get("reason", ""),
            )
    except Exception as e:
        print(f"  LLM 调用失败: {e}，回退 Mock")

    return _llm_verify_mock(product_a, product_b)


# ========== 辅助函数 ==========

def _title_overlap(title_a: str, title_b: str) -> float:
    """标题字符重合度（Jaccard-like）"""
    set_a = set(title_a.replace(" ", ""))
    set_b = set(title_b.replace(" ", ""))
    if not set_a or not set_b:
        return 0.0
    intersection = set_a & set_b
    union = set_a | set_b
    return len(intersection) / len(union)


# ========== 主匹配流程 ==========

def match_products(
    source_products: List[Product],
    target_products: List[Product],
    api_key: Optional[str] = None,
    use_llm: bool = True,
) -> List[MatchResult]:
    """
    跨平台同款匹配主流程

    Args:
        source_products: 源平台商品列表（如淘宝）
        target_products: 目标平台商品列表（如拼多多）
        api_key: 通义千问 API Key
        use_llm: 是否使用 LLM 复核（False 则只用 Mock）

    Returns:
        匹配结果列表
    """
    if not source_products or not target_products:
        return []

    # Step 1: 生成 Embedding
    print("\n[匹配] Step 1/3: 生成商品 Embedding...")
    source_texts = [p.get_text_for_embedding() for p in source_products]
    target_texts = [p.get_text_for_embedding() for p in target_products]
    source_vecs = embed_products(source_texts, api_key)
    target_vecs = embed_products(target_texts, api_key)

    results = []
    has_api = bool(api_key or os.environ.get("DASHSCOPE_API_KEY"))

    # Step 2 & 3: 对每个源商品，做粗排 + 精排 + LLM 复核
    print("[匹配] Step 2/3: 向量粗排 + 规格精排...")
    for i, src_product in enumerate(source_products):
        # 粗排
        candidates = coarse_rank(source_vecs[i], target_vecs, top_k=10, threshold=0.3)

        for j, vec_score in candidates:
            tgt_product = target_products[j]

            # 精排
            spec_score = spec_match_score(src_product.specs, tgt_product.specs)

            # 加权最终分 = 0.5*向量相似度 + 0.3*规格匹配度 + 0.2*标题重合度
            title_sim = _title_overlap(src_product.title, tgt_product.title)
            final_score = 0.5 * vec_score + 0.3 * spec_score + 0.2 * title_sim

            if final_score < 0.3:
                continue

            # LLM 复核
            if use_llm and has_api:
                actual_key = api_key or os.environ["DASHSCOPE_API_KEY"]
                verdict, confidence, reason = _llm_verify_api(src_product, tgt_product, actual_key)
            else:
                verdict, confidence, reason = _llm_verify_mock(src_product, tgt_product)

            results.append(MatchResult(
                source_product_id=src_product.id,
                target_product_id=tgt_product.id,
                source_title=src_product.title,
                target_title=tgt_product.title,
                source_price=src_product.price,
                target_price=tgt_product.price,
                vector_score=round(vec_score, 4),
                spec_score=round(spec_score, 4),
                final_score=round(final_score, 4),
                llm_verdict=verdict,
                llm_confidence=round(confidence, 4),
                llm_reason=reason,
            ))

    # 按 final_score 降序排序
    results.sort(key=lambda x: x.final_score, reverse=True)
    print(f"[匹配] Step 3/3: 完成，共 {len(results)} 个候选匹配对")
    return results
