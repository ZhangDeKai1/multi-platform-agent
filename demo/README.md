# 多平台选品侦察 Agent Demo

跨平台（淘宝/拼多多/闲鱼）同款商品匹配 + 利润计算 + 风险评估的 CLI Demo。

## 安装

```bash
pip install -r requirements.txt
```

## 运行

```bash
# Mock 模式（不需要 API Key，使用确定性伪向量）
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl

# 通义千问 API 模式（推荐，需要 API Key）
export DASHSCOPE_API_KEY=your_key_here
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl

# 或者通过参数传入 API Key
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl --api-key your_key_here

# 仅 Mock 模式（跳过 LLM 复核）
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl --no-llm

# 显示 Top-10 匹配详情
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl --top-n 10
```

## 预期输出

Demo 会输出一个 Markdown 格式的匹配结果表：

```
序号 | 源商品(淘宝)                   | 目标商品(拼多多)                 | 向量分  | 精排分  | 最终分  | LLM  | 毛利率    | 风险
1    | 华为Mate60 Pro 256GB 黑色...  | 华为Mate60Pro 256G 黑色...       | 0.8500 | 0.9500 | 0.8900 | 是   | 8.5%     | 低
...
```

以及 Top-N 匹配对的详细信息和推荐机会摘要。

## 样本数据

- `data/taobao_sample.jsonl`：10 条淘宝商品（售价较高）
- `data/pdd_sample.jsonl`：20 条拼多多商品（采购价较低）

数据覆盖场景：
- 5 对明确同款（如华为Mate60 Pro、小米14 Ultra、Nike Air Max 270 等）
- 2 对近似但不同款（AirPods Pro 2 vs AirPods 3、戴森V15 vs V12）
- 其余为无匹配的独立商品

## 模块说明

| 文件 | 功能 |
|---|---|
| `models.py` | 数据模型（Product、MatchResult） |
| `embedder.py` | Embedding 生成（通义千问 API / Mock） |
| `matcher.py` | 同款匹配三级漏斗（粗排 + 精排 + LLM 复核） |
| `profit.py` | 利润计算（毛利 = 售价 - 采购价 - 运费 - 佣金 - 推广） |
| `risk.py` | 风险评估（价格异常 + 店铺评分 + 品牌侵权检测） |
| `cli.py` | CLI 入口，串联所有模块 |

## 技术细节

- **向量检索**：Demo 用 numpy 余弦相似度；生产推荐 Milvus
- **Embedding**：通义千问 text-embedding-v3（1024 维）
- **LLM 复核**：通义千问 qwen-plus
- **Mock 模式**：无 API Key 时自动回退，使用基于文本哈希的确定性伪向量
