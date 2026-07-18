# 多平台选品侦察 Agent Demo

跨平台(淘宝/拼多多/闲鱼)同款商品匹配 + 利润计算 + 风险评估 + **方案生成 + 多渠道推送**的 CLI Demo。

## 安装

```bash
pip install -r requirements.txt
```

## 运行

```bash
# Mock 模式(不需要 API Key,使用确定性伪向量),默认生成 Markdown 报告
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl

# 通义千问 API 模式(推荐,需要 API Key)
export DASHSCOPE_API_KEY=your_key_here
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl

# 或者通过参数传入 API Key
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl --api-key your_key_here

# 仅 Mock 模式(跳过 LLM 复核)
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl --no-llm

# 显示 Top-10 匹配详情
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl --top-n 10

# 多通道推送:Markdown 报告 + 企业微信机器人
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl \
    --push markdown,wechat --webhook https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxx

# 通用 HTTP POST(接入飞书/钉钉/自建系统)
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl \
    --push http --webhook https://your-server.com/api/collect

# 自定义过滤阈值(放宽条件,看更多机会)
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl \
    --margin-threshold 15 --score-threshold 0.7

# 关闭方案生成,只输出原始匹配表格
python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl --no-recommend
```

## CLI 参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--taobao` | 必填 | 淘宝商品 JSONL 路径 |
| `--pdd` | 必填 | 拼多多商品 JSONL 路径 |
| `--top-n` | 5 | 终端输出 Top-N 匹配详情 |
| `--no-llm` | False | 跳过 LLM 复核(用 Mock) |
| `--api-key` | 环境变量 | 通义千问 API Key |
| `--push` | `markdown` | 推送通道,逗号分隔:`markdown`/`wechat`/`http` |
| `--webhook` | None | wechat/http 通道的 URL |
| `--report-dir` | `./reports` | Markdown 报告保存目录 |
| `--margin-threshold` | 25 | 毛利率过滤阈值(%) |
| `--score-threshold` | 0.85 | 匹配分过滤阈值 |
| `--no-recommend` | False | 关闭方案生成,只输出原始表格 |

## 预期输出

### 终端输出

Demo 会在终端输出一个匹配结果表:

```
序号 | 源商品(淘宝)                   | 目标商品(拼多多)                 | 向量分  | 精排分  | 最终分  | LLM  | 毛利率    | 风险
1    | 华为Mate60 Pro 256GB 黑色...  | 华为Mate60Pro 256G 黑色...       | 0.8500 | 0.9500 | 0.8900 | 是   | 8.5%     | 低
...
```

以及 Top-N 匹配对的详细信息。

### Markdown 报告

默认会在 `./reports/` 目录生成 Markdown 报告(`report_YYYYMMDD_HHMMSS.md`),包含:

- **摘要**:匹配对总数、推荐机会数量(囤货/代发分布)、平均毛利率
- **推荐机会详情**:每个机会包含商品信息表格、利润分析、风险评估、行动方案
- **行动方案**:策略(代发/囤货)、理由、建议首批量、预期日销、回本周期等
- **风险提示**:免责声明和过滤阈值说明

示例报告片段:

```markdown
### 1. [囤货] 不锈钢保温杯 500ml 便携水杯 商务简约

| 项 | 销售端 | 采购端 |
|---|---|---|
| 平台 | taobao | pdd |
| 价格 | ¥89.0 | ¥49.0 |
| 店铺 | 家居生活馆 | 家居百货店(4.7分, 1000天) |
| 7日销量 | 2000 | 3500 |

- **利润**: 单件毛利 ¥8.38 / 毛利率 21.0%
- **风险**: 低
- **行动方案**:
  - 策略: 囤货
  - 理由: 利润率高(21.0%≥20.0%)、销量稳定(7日3500件≥50)、店铺可靠(4.7分,1000天老店)
  - 建议首批量: 2100 件(7天周转)
  - 首批投入: ¥102900.00
  - 预期日销: 300.0 件
  - 回本周期: 约 41 天
```

## 样本数据

- `data/taobao_sample.jsonl`:13 条淘宝商品(售价较高)
- `data/pdd_sample.jsonl`:23 条拼多多商品(采购价较低)

数据覆盖场景:
- 品牌商品:华为、小米、Nike、Sony、优衣库、戴森、兰蔻、乐高(有品牌侵权风险)
- 通用商品:硅胶手机壳、Type-C 数据线、不锈钢保温杯(低风险,适合推荐)
- 近似但不同款:AirPods Pro 2 vs AirPods 3、戴森V15 vs V12

## 模块说明

| 文件 | 功能 |
|---|---|
| `models.py` | 数据模型(Product、MatchResult、Recommendation、ActionPlan) |
| `embedder.py` | Embedding 生成(通义千问 API / Mock) |
| `matcher.py` | 同款匹配三级漏斗(粗排 + 精排 + LLM 复核) |
| `profit.py` | 利润计算(毛利 = 售价 - 采购价 - 运费 - 佣金 - 推广) |
| `risk.py` | 风险评估(价格异常 + 店铺评分 + 品牌侵权检测) |
| `recommender.py` | 方案生成(代发 vs 囤货决策 + 关键指标计算) |
| `pusher.py` | 推送通道(Markdown 报告 / 企业微信 Webhook / 通用 HTTP POST) |
| `cli.py` | CLI 入口,串联所有模块 |

## 方案生成逻辑

`recommender.py` 基于匹配结果生成可执行方案:

**决策规则**:
- **囤货门槛**:毛利率 ≥ margin_threshold + 5%、7日销量 ≥ 50、店铺评分 ≥ 4.7、开店天数 ≥ 365
- **代发货门槛**:毛利率 ≥ margin_threshold、7日销量 ≥ 10、店铺评分 ≥ 4.5、开店天数 ≥ 180
- **前置条件**:风险等级为"低" + LLM 确认同款

**关键指标计算**:
- 预期日销 = 目标端 7日日均销量 × 0.6(跨平台折损系数)
- 建议首批量(囤货)= 预期日销 × 7天(向上取整)
- 回本周期 = 首批投入 / (预期日销 × 单件毛利)

## 技术细节

- **向量检索**:Demo 用 numpy 余弦相似度;生产推荐 Milvus
- **Embedding**:通义千问 text-embedding-v3(1024 维)
- **LLM 复核**:通义千问 qwen-plus
- **Mock 模式**:无 API Key 时自动回退,使用基于文本哈希的确定性伪向量
- **推送通道**:支持 Markdown 本地报告、企业微信机器人、通用 HTTP POST
