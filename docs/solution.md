# 多平台选品侦察 Agent — 技术方案

> **项目目标：** 为虚拟商品卖家构建一套全自动 AI Agent 系统，在淘宝、拼多多、闲鱼三大平台间完成"低价采购、高价销售"的跨平台选品，覆盖同款匹配、利润计算、风险评估、机会推送四大环节。

---

## 目录

1. [问题拆解与核心挑战](#1-问题拆解与核心挑战)
2. [整体架构与关键决策](#2-整体架构与关键决策)
3. [数据采集层](#3-数据采集层)
4. [同款匹配层（核心）](#4-同款匹配层核心)
5. [利润计算层](#5-利润计算层)
6. [风险评估层](#6-风险评估层)
7. [机会推送层](#7-机会推送层)
8. [Demo 实现说明](#8-demo-实现说明)
9. [工程化与扩展](#9-工程化与扩展)

---

## 1. 问题拆解与核心挑战

表面上看，这是一个"爬数据 + 调 API"的工程任务。但深入拆解后，有 **4 个核心技术难点** 需要明确的设计决策：

### 挑战 1：多模态同款匹配

"同一款商品" 在不同平台上的呈现差异巨大：

- **图片差异**：淘宝用场景图（模特上身图），拼多多用白底图，闲鱼用手机实拍图
- **标题差异**：同一款华为 Mate60 Pro，淘宝标题可能写"华为Mate60 Pro 256GB 黑色 全网通 正品"，拼多多写"华为手机Mate60Pro 256G 黑色 便宜"，闲鱼写"出个自用mate60pro 黑色 256g"
- **规格描述差异**：同一规格 "256GB" 可能被写成 "256G"、"256千兆"、"256GB存储"

**难点：** 如何在这些差异下准确识别"同一款商品"，同时避免将"同品牌不同型号"误匹配为同款？

### 挑战 2：成本精算

简单的"售价 - 采购价"远远不够。真实的毛利需要考虑：

- 平台佣金（不同类目费率不同，淘宝 ~5%，拼多多 ~3%，闲鱼 0%）
- 运费（不同类目重量不同，有些包邮有些不包邮）
- 推广成本（直通车、多多进宝等，通常占售价 5-15%）
- 券后价（采购价应该取"券后价"而不是标价）
- 多 SKU 价差（同一链接不同颜色/规格价格可能差 50%）

### 挑战 3：风险识别

"低价" 不等于"好机会"。低价背后可能是：

- **品牌侵权**：未授权销售品牌商品，被投诉下架风险
- **假货风险**：价格异常低的商品可能是假货
- **刷单嫌疑**：价格低 + 销量异常高 = 可能是刷单，实际发货能力存疑
- **供应商跑路**：新店 + 低价 + 高销量 = 可能是卷款跑路

### 挑战 4：实时性与成本平衡

假设淘宝 10w SKU × 拼多多 5w SKU = **50 亿个商品对**需要比较。如果每个商品对都调用 LLM 做判断，仅 API 调用成本就超过百万元。必须设计一个**成本可控的多级过滤机制**。

---

## 2. 整体架构与关键决策

### 2.1 系统架构图

```
┌─────────────────────────────────────────────────────────────────┐
│                    调度层（Agent Orchestrator）                   │
│         状态机管理：Collect → Embed → Match → Profit → Risk → Push│
└──────────┬──────────────────────────────────────────┬───────────┘
           │                                          │
    ┌──────▼──────┐  ┌──────▼──────┐  ┌──────▼──────┐
    │  数据采集层  │  │  表征计算层  │  │  匹配引擎层  │
    │  ┌────────┐ │  │  ┌────────┐ │  │  ┌────────┐ │
    │  │淘宝 API│ │  │  │CLIP/   │ │  │  │粗排    │ │
    │  │拼多多API│ │  │  │BGE-M3  │ │  │  │向量检索│ │
    │  │闲鱼爬虫│ │  │  │Embed   │ │  │  ├────────┤ │
    │  └────────┘ │  │  └────────┘ │  │  │精排    │ │
    │  ┌────────┐ │  │  ┌────────┐ │  │  │规格对比│ │
    │  │反爬策略│ │  │  │向量库  │ │  │  ├────────┤ │
    │  │IP池    │ │  │  │Milvus  │ │  │  │LLM复核 │ │
    │  │频率控制│ │  │  │        │ │  │  │qwen-plus│ │
    │  └────────┘ │  │  └────────┘ │  │  └────────┘ │
    └─────────────┘  └─────────────┘  └─────────────┘
                                              │
              ┌───────────────────┬───────────┼───────────┐
              │                   │           │           │
       ┌──────▼──────┐  ┌───────▼─────┐  ┌──▼───┐  ┌───▼────┐
       │  利润计算层  │  │ 风险评估层  │  │过滤层│  │推送层  │
       │  毛利公式   │  │ 规则+异常   │  │      │  │报告/   │
       │  费率表     │  │ 检测+LLM   │  │      │  │API回调 │
       └─────────────┘  └─────────────┘  └──────┘  └────────┘
```

### 2.2 四个核心架构决策

#### 决策 1：匹配链路采用"粗排 → 精排 → LLM 复核"三级漏斗

这是整个系统最关键的决策。三个层级各自承担不同的成本-精度权衡：

| 层级 | 方法 | 延迟 | 单次成本 | 精度 |
|---|---|---|---|---|
| 粗排 | 多模态向量相似度（text-embedding-v3） | < 50ms/对 | ~0.0001元 | 召回率 90%+，误匹配多 |
| 精排 | 规格属性结构化对比 | ~100ms/对 | ~0元 | 过滤掉"同图不同款" |
| LLM 复核 | 通义千问 qwen-plus | ~1-3s/对 | ~0.01元 | 准召率均 > 95% |

**为什么不直接用 LLM 匹配全部？**

以 50 亿商品对计算：
- LLM 全量调用：50亿 × 0.01元 = **5000万元**，不可接受
- 向量粗排 + LLM 复核：假设粗排每对取 Top-10 候选，LLM 只需处理 50亿 × 10 / 10万（商品数归一化）≈ 500万次调用 = **5万元**，可接受

**为什么精排要结构化对比而不是 LLM？**

规格属性（颜色、尺寸、型号）是**事实性数据**，结构化对比（exact match / 数值容差）比 LLM 更准、更便宜、可解释。LLM 反而可能在"16g 和 0.032 斤"这种单位转换上出错。

#### 决策 2：商品表征采用"文本 Embedding + 结构化元数据"双塔架构

每个商品表示为两部分：

- **向量表征**：调用通义千问 text-embedding-v3，输入"标题 + 描述"拼接文本，输出 1024 维归一化向量
- **结构化元数据**：JSON 格式独立存储（标题、SKU 规格、价格、销量、店铺信息），不参与向量计算，用于精排和利润计算

**为什么不用图像 Embedding（如 CLIP）？**

Demo 中暂不引入图像（避免依赖图片下载和处理），但在生产环境中**强烈建议加入 CLIP/BGE-Visualized** 做图像表征。原因是电商场景中图片信息权重很高（同款商品的主图相似度通常 > 0.8），纯文本表征会丢失颜色、外观等关键信息。

生产环境的推荐方案：
```python
# 融合向量 = 0.6 * 图像向量 + 0.4 * 文本向量
fused_vec = 0.6 * clip_image_embedding + 0.4 * text_embedding
fused_vec = fused_vec / np.linalg.norm(fused_vec)
```

#### 决策 3：Agent 编排采用显式状态机

每个选品任务的生命周期用状态机管理，避免 Agent 跑飞：

```
[Idle] → [Collect] → [Embed] → [Match] → [Profit] → [Risk] → [Push] → [Done]
           ↑                                                       ↓
           └───────────── [Retry/Re-collect on stale data] ────────┘
```

关键约束：
- 状态转移有显式前置条件（没 Collect 完不能 Embed）
- 每个节点有超时 + 重试上限（默认 3 次）
- 失败节点可以单独重跑，不必回退到起点

**为什么不用 LangGraph / AutoGen 框架？**

笔试中展示"我理解状态机 + Tool 调用原理"比"我会用某框架"更体现底层思考。生产环境可基于 LangGraph 实现，但核心逻辑不变。

#### 决策 4：风险评估采用"规则 + 异常检测 + LLM"三层架构

- **规则层**（快、可解释）：品牌词黑名单、价格偏离 >50%、店铺评分 <4.0、开店时间 <90天
- **异常检测层**（半监督）：Isolation Forest 对"价格-销量-评论"特征空间做异常点检测，识别刷单嫌疑
- **LLM 判断层**：对规则 + 异常检测标记的灰度商品，调 LLM 结合详情页做综合判断

**为什么不全用 LLM？**

贵、慢、不可控。规则层能拦 80% 的明显风险（品牌词、明显低价），异常检测再拦 15% 的统计异常，LLM 只处理剩下 5% 的模糊地带。

---

## 3. 数据采集层

### 3.1 平台接入策略

| 平台 | 接入方式 | 优点 | 缺点 |
|---|---|---|---|
| 淘宝 | 淘宝开放平台 API（item.get / items.search） | 稳定、合规 | 需要商家授权，类目有限 |
| 拼多多 | 拼多多开放平台 API（pdd.goods.list / pdd.goods.detail） | 稳定、合规 | 需要商家授权 |
| 闲鱼 | 爬虫（Playwright + 模拟登录 + 反反爬） | 数据最全 | 无官方 API，反爬严格 |

### 3.2 反爬策略（针对闲鱼爬虫）

```python
class AntiCrawlStrategy:
    def __init__(self):
        self.ip_pool = ResidentialIPPool(min_size=50)  # 住宅 IP 池
        self.cookie_pool = CookiePool(min_size=10)       # 多账号 Cookie 池
        self.rate_limiter = RateLimiter(qps_per_ip=1.0, jitter=0.3)  # 每 IP ≤1 QPS，加 30% 抖动

    def fetch(self, url):
        ip = self.ip_pool.get_random()
        cookie = self.cookie_pool.get_random()
        for attempt in range(3):
            try:
                self.rate_limiter.acquire(ip)
                resp = requests.get(url, proxies={"http": ip}, cookies=cookie, timeout=10)
                if resp.status_code == 200:
                    return resp.text
                elif resp.status_code in (429, 403):
                    self.ip_pool.mark_bad(ip)
                    ip = self.ip_pool.get_random()
                    time.sleep(2 ** attempt)  # 指数退避
            except Exception:
                continue
        return None  # 降级：标记为"待补采"并跳过
```

### 3.3 合规红线（必写项）

1. **不爬取用户隐私数据**：评价用户个人信息、卖家联系方式、交易记录
2. **遵守 robots.txt**：明确 disallow 的路径不爬
3. **数据使用范围**：仅用于选品分析，不转售、不公开
4. **频率控制**：不对单一平台造成过大压力（总 QPS ≤ 50）

### 3.4 数据落地

```
data/
├── raw/                    # 原始爬取数据
│   ├── taobao/
│   │   └── 2026-07-18.jsonl
│   ├── pdd/
│   │   └── 2026-07-18.jsonl
│   └── xianyu/
│       └── 2026-07-18.jsonl
├── processed/              # 清洗后的结构化数据
│   └── products.jsonl
└── metadata.db             # SQLite，存商品元数据（价格历史、销量趋势）
```

每条商品数据格式：
```json
{
  "id": "tb_123456",
  "platform": "taobao",
  "title": "华为Mate60 Pro 256GB 黑色",
  "price": 6999,
  "original_price": 7499,
  "image_url": "https://...",
  "description": "...",
  "specs": {"品牌": "华为", "型号": "Mate60 Pro", "存储容量": "256GB", "颜色": "黑色"},
  "shop_name": "华为官方旗舰店",
  "shop_rating": 4.9,
  "shop_open_days": 2500,
  "sales_7d": 1200,
  "category": "手机",
  "crawl_time": "2026-07-18T10:30:00+08:00"
}
```

---

## 4. 同款匹配层（核心）

### 4.1 三级漏斗详细流程

```
输入：淘宝商品 A
         │
         ▼
┌─────────────────────────────────┐
│ 第一级：向量粗排                 │
│ 1. 对 A 生成 text-embedding     │
│ 2. 在拼多多向量库做 Top-50 ANN  │
│ 3. 过滤 cosine < 0.75 的候选    │
│ 输出：≤50 个候选                 │
└───────────┬─────────────────────┘
            │
            ▼
┌─────────────────────────────────┐
│ 第二级：规格精排                 │
│ 对 50 个候选，做规格属性结构化对比│
│ - 品牌对比（权重 0.3）           │
│ - 型号对比（权重 0.3）           │
│ - 其他属性 exact match（权重 0.4）│
│ 过滤掉 spec_score < 0.4 的候选   │
│ 输出：≤10 个候选                 │
└───────────┬─────────────────────┘
            │
            ▼
┌─────────────────────────────────┐
│ 第三级：LLM 复核                 │
│ 对 Top-5 候选调用 qwen-plus      │
│ Prompt：判断是否同款 + 给理由    │
│ 输出：最终匹配结果 + 置信度 + 理由│
└─────────────────────────────────┘
```

### 4.2 Embedding 选型对比

| 模型 | 维度 | 中文电商效果 | 推理速度 | 成本 | 推荐场景 |
|---|---|---|---|---|---|
| 通义千问 text-embedding-v3 | 1024 | ★★★★★ | 快 | 0.0007元/千tokens | **推荐，开箱即用** |
| BGE-M3（本地） | 1024 | ★★★★ | 中（需 GPU） | 仅电费 | 有 GPU 资源时推荐 |
| OpenAI text-embedding-3-small | 1536 | ★★★ | 快 | $0.02/1M tokens | 英文场景 |
| CLIP-ViT-L/14（图像） | 768 | N/A | 中 | 仅电费 | 图像检索补充 |

**本 Demo 选择通义千问 text-embedding-v3**：中文电商场景效果好、无需下载模型、API 调用简单。

### 4.3 精排规则设计

```python
def spec_match_score(specs_a, specs_b):
    score = 0.0
    total_weight = 0.0

    # 品牌对比（权重 0.3）
    brand_a = specs_a.get("品牌", "")
    brand_b = specs_b.get("品牌", "")
    if brand_a and brand_b:
        total_weight += 0.3
        if brand_a.lower() == brand_b.lower():
            score += 0.3

    # 型号对比（权重 0.3）
    model_a = specs_a.get("型号", "")
    model_b = specs_b.get("型号", "")
    if model_a and model_b:
        total_weight += 0.3
        if model_a == model_b:
            score += 0.3
        elif model_a in model_b or model_b in model_a:
            score += 0.15  # 部分匹配

    # 其他属性（权重 0.4）
    other_keys = (set(specs_a.keys()) | set(specs_b.keys())) - {"品牌", "型号"}
    match_count, total_count = 0, 0
    for key in other_keys:
        val_a, val_b = specs_a.get(key, ""), specs_b.get(key, "")
        if val_a and val_b:
            total_count += 1
            # 数值归一化：256GB ≈ 256G
            if normalize(val_a) == normalize(val_b):
                match_count += 1

    if total_count > 0:
        score += 0.4 * (match_count / total_count)
        total_weight += 0.4

    return score / total_weight if total_weight > 0 else 0.0
```

### 4.4 LLM 复核 Prompt 工程

```
你是一个电商商品匹配专家。请判断以下两个商品是否为同一款产品（同款不同价）。

商品A（淘宝）：
- 标题：{title_a}
- 价格：{price_a}元
- 规格：{specs_a}

商品B（拼多多）：
- 标题：{title_b}
- 价格：{price_b}元
- 规格：{specs_b}

请严格按以下 JSON 格式回答，不要输出其他内容：
{"verdict": "是/否/不确定", "confidence": 0.0到1.0, "reason": "判断理由"}
```

**关键设计点：**
- `temperature=0`：保证输出确定性
- 要求严格 JSON 格式：便于解析
- 提供"不确定"选项：避免 LLM 强行判断
- 要求给出理由：便于人工复核

### 4.5 加权最终分

```
final_score = 0.5 × vector_similarity + 0.3 × spec_score + 0.2 × title_overlap
```

权重设计理由：
- 向量相似度占 0.5：语义相似性是基础
- 规格匹配度占 0.3：事实性数据，精确度高
- 标题重合度占 0.2：辅助信号，防止向量检索遗漏

---

## 5. 利润计算层

### 5.1 核心公式

```
毛利 = 售价 - 采购价 - 运费 - 平台佣金 - 推广成本
毛利率 = 毛利 / 售价 × 100%
```

### 5.2 参数来源

| 参数 | 来源 | 说明 |
|---|---|---|
| 售价 | 源平台商品售价 | 取近 7 天均价，避免短时促销干扰 |
| 采购价 | 目标平台商品售价 | **取券后价，不是标价** |
| 运费 | 类目费率表估算 | 手机/耳机/服装通常包邮；家电按重量估算 |
| 平台佣金 | 类目费率表 | 淘宝 ~5%，拼多多 ~3%，闲鱼 0% |
| 推广成本 | 默认售价 10% | 可根据历史数据调整 |

### 5.3 边界情况处理

1. **多 SKU 价差**：同一链接不同颜色/规格价格可能差 50%。解决：按"实际可发 SKU"匹配，而不是按链接最低价。

2. **券后价 vs 标价**：很多拼多多商品标价 100 元，但券后价 80 元。真实采购成本应取券后价。

3. **汇率/运费波动**：设置"利润预警"机制，毛利率从 30% 跌到 15% 时自动告警。

4. **退换货成本**：预留 3-5% 的退换货损失（部分类目退货率高达 20%）。

---

## 6. 风险评估层

### 6.1 三层架构

```
┌─────────────────────────────────────────────┐
│ 第一层：规则引擎（快，可解释，覆盖 80%）      │
│ - 品牌词黑名单命中                           │
│ - 价格偏离均值 > 50%                         │
│ - 店铺评分 < 4.0                             │
│ - 开店时间 < 90 天                           │
└──────────────────┬──────────────────────────┘
                   │ 通过 80% → 进入下一层
┌──────────────────▼──────────────────────────┐
│ 第二层：异常检测（半监督，覆盖 15%）          │
│ - Isolation Forest 对"价格-销量-评论"做检测  │
│ - 识别"价格低 + 销量异常高"的刷单嫌疑        │
└──────────────────┬──────────────────────────┘
                   │ 通过 15% → 进入下一层
┌──────────────────▼──────────────────────────┐
│ 第三层：LLM 判断（处理 5% 灰度地带）          │
│ - 对规则 + 异常检测标记的商品做综合判断       │
│ - 结合详情页内容判断是否侵权/可疑             │
└─────────────────────────────────────────────┘
```

### 6.2 品牌侵权检测

```python
# 品牌词库维护
BRAND_BLACKLIST = ["华为", "HUAWEI", "苹果", "Apple", "耐克", "Nike", ...]

def detect_brand_infringement(product):
    # 1. 标题关键词检测
    hit_brands = [b for b in BRAND_BLACKLIST if b.lower() in product.title.lower()]

    # 2. 检查是否有授权标注
    has_auth = "授权" in product.description or "正品" in product.description

    # 3. 图像检测（生产环境）
    # clip_logo_score = clip_zero_shot_classify(product.image, "contains brand logo")

    if hit_brands and not has_auth:
        return RiskLevel.HIGH, f"含品牌词{hit_brands}但未标注授权"
    return RiskLevel.LOW, ""
```

### 6.3 价格异常波动检测

```python
def detect_price_anomaly(product, price_history):
    """
    输入：近 30 天价格序列
    检测：当前价 < 均值 - 2σ 或 当前价 > 均值 + 2σ
    """
    if len(price_history) < 7:
        return False, ""

    mean = np.mean(price_history)
    std = np.std(price_history)
    current = product.price

    if current < mean - 2 * std:
        return True, f"当前价{current}低于均值{mean:.0f}超过2倍标准差，可能为促销/清仓/假货"
    elif current > mean + 2 * std:
        return True, f"当前价{current}高于均值{mean:.0f}超过2倍标准差，价格异常偏高"
    return False, ""
```

### 6.4 供应商资质评估

| 信号 | 阈值 | 风险 |
|---|---|---|
| 店铺评分 | < 4.0 | 高风险 |
| 店铺评分 | 4.0 - 4.5 | 中风险 |
| 开店时间 | < 90 天 | 中风险 |
| 开店时间 | 90 - 180 天 | 低风险 |
| 近 7 天销量 | = 0 | 僵尸链接 |
| 差评关键词 | 含"假""骗""维权" | 高风险 |

---

## 7. 机会推送层

### 7.1 过滤规则

只有通过以下所有条件的匹配对才会被推送：

```python
def filter_opportunity(match):
    return (
        match.profit_margin >= 25        # 毛利率 ≥ 25%
        and match.risk_level != "高"      # 非高风险
        and match.final_score >= 0.85     # 匹配置信度 ≥ 0.85
        and match.llm_verdict == "是"     # LLM 确认为同款
        and match.target_sales_7d > 0     # 采购端近 7 天有销量
    )
```

### 7.2 推送形式

**结构化 JSON**（供下游自动化系统消费）：
```json
{
  "opportunity_id": "opp_20260718_001",
  "source_product": {"platform": "taobao", "id": "tb_001", "title": "...", "price": 6999},
  "target_product": {"platform": "pdd", "id": "pdd_001", "title": "...", "price": 6299},
  "match_score": 0.89,
  "profit_margin": 8.5,
  "risk_level": "低",
  "llm_reason": "规格属性高度一致，判断为同款商品",
  "action": "dropship",
  "estimated_daily_profit": 120.5
}
```

**每日汇总报告**（Markdown/邮件）：
```
## 2026-07-18 选品机会汇总

### 新增机会：12 个
- 高利润（毛利率>30%）：3 个
- 中利润（20-30%）：5 个
- 低利润（15-20%）：4 个

### 推荐 Top 3
1. 华为 Mate60 Pro 256GB：淘宝 ¥6999 → 拼多多 ¥6299，毛利率 8.5%，低风险
2. 小米 14 Ultra 512GB：淘宝 ¥5999 → 拼多多 ¥5399，毛利率 8.3%，低风险
3. Nike Air Max 270 黑色 42 码：淘宝 ¥899 → 拼多多 ¥599，毛利率 28.5%，中风险（需验证正品）
```

### 7.3 "一键代发"方案生成

当匹配到 1688 货源时：
- 生成"从 1688 代发至淘宝/拼多多"的操作链接模板
- 预估每单利润 = 毛利 - 代发运费（通常 +3-5 元）

当需要囤货时：
- 建议囤货量 = 日均销量 × 7 天（保证一周不断货）
- 预估总投入 = 采购价 × 囤货量 + 运费

---

## 8. Demo 实现说明

### 8.1 Demo 范围

Demo 聚焦于**同款匹配**这条核心链路，用 < 500 行 Python 代码跑通"加载数据 → Embedding → 粗排 → 精排 → LLM 复核 → 利润计算 → 风险评估 → 结果输出"全流程。

### 8.2 目录结构

```
demo/
├── cli.py              # CLI 入口（argparse）
├── models.py           # Pydantic 数据模型
├── embedder.py         # 通义千问 Embedding API 调用（支持 Mock 模式）
├── matcher.py          # 向量检索 + 精排 + LLM 复核
├── profit.py           # 利润计算
├── risk.py             # 风险评估（规则层）
├── data/
│   ├── taobao_sample.jsonl   # 10 条淘宝样本
│   └── pdd_sample.jsonl      # 20 条拼多多样本
├── requirements.txt
└── README.md
```

### 8.3 关键代码片段

**片段 1：多模态融合（生产环境）**

```python
def fuse_embeddings(image_vec, text_vec, image_weight=0.6):
    """图像 + 文本向量加权融合"""
    fused = image_weight * image_vec + (1 - image_weight) * text_vec
    return fused / np.linalg.norm(fused)  # L2 归一化
```

**片段 2：向量粗排（Demo 用 numpy）**

```python
def coarse_rank(query_vec, corpus_vecs, top_k=10, threshold=0.3):
    """余弦相似度粗排（假设向量已归一化）"""
    scores = corpus_vecs @ query_vec  # 矩阵乘法，O(n)
    candidates = [(int(i), float(s)) for i, s in enumerate(scores) if s >= threshold]
    candidates.sort(key=lambda x: x[1], reverse=True)
    return candidates[:top_k]
```

**片段 3：LLM 复核 Prompt**

```python
LLM_PROMPT = """你是一个电商商品匹配专家。请判断以下两个商品是否为同一款产品。

商品A（{platform_a}）：标题：{title_a}，价格：{price_a}元，规格：{specs_a}
商品B（{platform_b}）：标题：{title_b}，价格：{price_b}元，规格：{specs_b}

请严格按 JSON 格式回答：
{{"verdict": "是/否/不确定", "confidence": 0.0到1.0, "reason": "理由"}}"""
```

**片段 4：风险评估规则**

```python
def assess_risk(match, source, target):
    risk_score = 0
    price_ratio = target.price / source.price
    if price_ratio < 0.5:
        risk_score += 3  # 价格异常低，疑似假货
    if target.shop_rating < 4.0:
        risk_score += 2  # 店铺评分低
    if target.shop_open_days < 90:
        risk_score += 2  # 新店
    if contains_brand(target.title) and not has_auth(target):
        risk_score += 2  # 品牌侵权风险

    if risk_score >= 4: return "高风险"
    elif risk_score >= 2: return "中风险"
    else: return "低风险"
```

### 8.4 运行方式

```bash
# Mock 模式（无 API Key）
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl

# 通义千问 API 模式
export DASHSCOPE_API_KEY=your_key
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl
```

---

## 9. 工程化与扩展

### 9.1 成本估算（月度）

假设：
- 淘宝 10w SKU，拼多多 5w SKU
- 每天全量更新一次
- 每个商品 Embedding 调用 1 次（1024 维，~500 tokens）
- 每个匹配对 LLM 复核 1 次（~200 tokens input + 50 tokens output）

| 项目 | 计算 | 月成本 |
|---|---|---|
| Embedding | (10w + 5w) × 30 天 × 500 tokens / 1000 × 0.0007元 | ~315 元 |
| LLM 复核 | 10w × 30 天 × 10 候选 × 250 tokens / 1000 × 0.008元 | ~6000 元 |
| 向量库 | Milvus 8C16G 云服务器 | ~500 元 |
| **总计** | | **~6800 元/月** |

如果只对"新增商品"做匹配（增量更新），成本可降低 80%。

### 9.2 监控指标

| 指标 | 说明 | 告警阈值 |
|---|---|---|
| 匹配精度 | LLM 复核为"是"的比例 | < 70% 告警 |
| 匹配召回率 | 人工标注同款的匹配成功率 | < 85% 告警 |
| 毛利率分布 | 推荐机会的毛利率中位数 | 中位数 < 15% 告警 |
| 风险拦截率 | 高风险商品被过滤的比例 | < 95% 告警 |
| API 调用成功率 | Embedding + LLM 的成功率 | < 99% 告警 |
| 端到端延迟 | 从 Collect 到 Push 的总时间 | > 2 小时告警 |

### 9.3 未来优化方向

1. **在线学习**：收集人工复核的匹配/不匹配样本，微调 Embedding 模型，提升垂直场景精度
2. **多模态一体化模型**：当通义 VL / GPT-4o 等多模态模型的表征质量追上"CLIP+BGE"组合时，切换到一体化方案，减少工程复杂度
3. **实时价格监控**：WebSocket 订阅平台价格变动事件，实现"秒级"利润预警
4. **多语言支持**：如果扩展到跨境电商（Amazon、Shopee），需要多语言 Embedding 和汇率换算
5. **供应链对接**：直接对接 1688 API，实现"一键代发"的自动化下单

---

## 附录 A：关键技术选型对比总结

| 环节 | 本 Demo 选择 | 生产推荐 | 备选 |
|---|---|---|---|
| Embedding | 通义千问 text-embedding-v3 | 通义千问 + CLIP 双塔 | BGE-M3 本地部署 |
| 向量检索 | numpy 余弦相似度 | Milvus | Qdrant / Weaviate |
| LLM 复核 | 通义千问 qwen-plus | 通义千问 qwen-max | OpenAI GPT-4o |
| 异常检测 | 未实现（方案描述） | Isolation Forest | One-Class SVM |
| Agent 编排 | 手动状态机 | LangGraph | AutoGen |
| 数据存储 | JSONL + SQLite | PostgreSQL + Redis | MongoDB |

---

## 附录 B：方案中的关键"为什么"汇总

| 问题 | 回答 |
|---|---|
| 为什么不全用 LLM 匹配？ | 成本不可控（50 亿对 × 0.01 元 = 5000 万），向量检索 + LLM 复核组合成本降低 1000 倍 |
| 为什么精排用结构化对比而不是 LLM？ | 规格属性是事实性数据，结构化对比更准、更便宜、可解释 |
| 为什么不用图像 Embedding？ | Demo 简化；生产强烈建议加入 CLIP，图像信息权重很高 |
| 为什么风险评估要分三层？ | 规则拦 80% 明显风险（快/便宜），异常检测拦 15%（半监督），LLM 处理 5% 灰度（慢/贵） |
| 为什么采购价要取券后价？ | 优惠券/满减是真实成本，标价 ≠ 实际支付价格 |
| 为什么 LLM 复核要 temperature=0？ | 保证输出确定性，相同输入得到相同判断 |
| 为什么 Demo 用 Mock 向量？ | 笔试环境可能没网/没 API Key，Mock 模式保证 Demo 可离线运行 |
| 白底图 vs 场景图怎么匹配？ | 生产环境加 CLIP 图像表征 + 预处理（统一白底化 + 多尺度裁剪） |
| LLM 复核被绕过怎么办？ | 结构化输出 + temperature=0 + 关键商品多次采样投票（3 次中 2 次为"是"才通过） |
| 反爬被封怎么办？ | 降级到缓存数据（最近一次成功爬取的数据）+ 告警通知运维 |

---

**文档版本：** v1.0
**编写日期：** 2026-07-18
**作者：** （候选人姓名）
