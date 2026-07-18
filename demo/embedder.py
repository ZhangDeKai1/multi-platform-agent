"""
Embedding 模块
调用通义千问 text-embedding-v3 API 生成商品文本向量
支持 Mock 模式（无 API Key 时使用确定性随机向量，保证 Demo 可离线运行）
"""
import os
import time
import numpy as np
from typing import List, Optional


# Embedding 维度（text-embedding-v3 输出 1024 维）
EMBEDDING_DIM = 1024


# 关键词表（用于 Mock 模式，使相似文本产生相近向量）
_MOCK_KEYWORDS = [
    "华为", "huawei", "mate60", "mate", "p60",
    "小米", "xiaomi", "14", "ultra", "手环",
    "耐克", "nike", "air", "max", "270",
    "苹果", "apple", "airpods", "pro",
    "索尼", "sony", "wh", "1000xm5", "1000xm4",
    "优衣库", "uniqlo", "羽绒",
    "戴森", "dyson", "v15", "v12", "吸尘",
    "兰蔻", "lancome", "小黑瓶", "精华",
    "雅诗兰黛", "小棕瓶",
    "乐高", "lego", "technic", "保时捷", "911",
    "256gb", "256g", "512gb", "512g", "128gb",
    "黑色", "白色", "蓝色",
    "全网通", "降噪", "运动",
]


def _mock_embed(text: str, dim: int = EMBEDDING_DIM) -> np.ndarray:
    """
    Mock 模式：基于文本中的关键词生成确定性伪向量。
    包含相同关键词的文本会产生相似的向量，模拟真实 Embedding 行为。
    """
    text_lower = text.lower()
    vec = np.zeros(dim, dtype=np.float32)

    # 基础随机分量（由整段文本哈希决定）
    base_seed = hash(text) % (2**31)
    base_rng = np.random.RandomState(base_seed)
    base_vec = base_rng.randn(dim).astype(np.float32) * 0.3

    # 关键词分量：每个匹配的关键词贡献一个固定方向的向量
    matched_count = 0
    for kw in _MOCK_KEYWORDS:
        if kw in text_lower:
            kw_seed = hash(f"kw_{kw}") % (2**31)
            kw_rng = np.random.RandomState(kw_seed)
            kw_vec = kw_rng.randn(dim).astype(np.float32)
            vec += kw_vec
            matched_count += 1

    # 叠加基础噪声
    vec += base_vec

    # 归一化
    vec = vec / (np.linalg.norm(vec) + 1e-8)
    return vec


def _call_api(texts: List[str], api_key: str, max_retries: int = 3) -> List[np.ndarray]:
    """
    调用通义千问 text-embedding-v3 API
    """
    try:
        import dashscope
        from dashscope import TextEmbedding
    except ImportError:
        raise ImportError("需要安装 dashscope: pip install dashscope>=1.14.0")

    dashscope.api_key = api_key
    results = []

    for text in texts:
        for attempt in range(max_retries):
            try:
                resp = TextEmbedding.call(
                    model="text-embedding-v3",
                    input=text,
                    dimension=EMBEDDING_DIM,
                    timeout=10,
                )
                if resp.status_code == 200:
                    vec = np.array(resp.output["embeddings"][0]["embedding"], dtype=np.float32)
                    results.append(vec)
                    break
                else:
                    print(f"  API 错误: {resp.code} - {resp.message}，重试 {attempt+1}/{max_retries}")
                    time.sleep(1 * (attempt + 1))
            except Exception as e:
                print(f"  请求异常: {e}，重试 {attempt+1}/{max_retries}")
                time.sleep(1 * (attempt + 1))
        else:
            print(f"  API 调用失败，回退 Mock 模式: {text[:30]}...")
            results.append(_mock_embed(text))

    return results


def embed_products(texts: List[str], api_key: Optional[str] = None) -> np.ndarray:
    """
    批量生成商品 Embedding 向量

    Args:
        texts: 商品文本列表（标题+描述拼接）
        api_key: 通义千问 API Key，为 None 时自动读取环境变量 DASHSCOPE_API_KEY，
                 仍为 None 则使用 Mock 模式

    Returns:
        numpy array, shape=(len(texts), EMBEDDING_DIM), dtype=float32, L2-normalized
    """
    if api_key is None:
        api_key = os.environ.get("DASHSCOPE_API_KEY")

    if not api_key:
        print("[Embedder] 未检测到 DASHSCOPE_API_KEY，使用 Mock 模式")
        vectors = [_mock_embed(t) for t in texts]
    else:
        print(f"[Embedder] 使用通义千问 API，处理 {len(texts)} 条文本...")
        vectors = _call_api(texts, api_key)

    return np.stack(vectors)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """计算两个向量的余弦相似度（假设输入已归一化）"""
    return float(np.dot(a, b))


def cosine_similarity_matrix(query: np.ndarray, corpus: np.ndarray) -> np.ndarray:
    """
    计算 query 向量与 corpus 中所有向量的余弦相似度
    query: shape=(dim,)
    corpus: shape=(n, dim)
    returns: shape=(n,)
    """
    return corpus @ query
