"""
CLI 入口 - 多平台选品侦察 Agent Demo
用法：python cli.py --taobao data/taobao_sample.jsonl --pdd data/pdd_sample.jsonl
"""
import argparse
import json
import sys
from pathlib import Path
from typing import List

from models import Product, MatchResult
from matcher import match_products
from profit import calculate_profit
from risk import assess_risk
from recommender import filter_and_recommend
from pusher import MarkdownReport, WeChatWorkWebhook, GenericHttpPush


def load_products(filepath: str) -> List[Product]:
    """从 JSONL 文件加载商品数据"""
    products = []
    path = Path(filepath)
    if not path.exists():
        print(f"错误：文件不存在 - {filepath}")
        sys.exit(1)

    with open(path, "r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                products.append(Product(**data))
            except json.JSONDecodeError as e:
                print(f"警告：{filepath} 第{line_num}行 JSON 解析失败: {e}")
            except Exception as e:
                print(f"警告：{filepath} 第{line_num}行数据校验失败: {e}")

    print(f"[加载] {filepath}: {len(products)} 条商品")
    return products


def print_results_table(results: List[MatchResult]) -> None:
    """以表格形式输出匹配结果"""
    if not results:
        print("\n未找到任何匹配结果。")
        return

    print("\n" + "=" * 120)
    print("跨平台选品匹配结果")
    print("=" * 120)
    header = f"{'序号':<4} | {'源商品(淘宝)':<30} | {'目标商品(拼多多)':<30} | {'向量分':<6} | {'精排分':<6} | {'最终分':<6} | {'LLM':<4} | {'毛利率':<8} | {'风险':<4}"
    print(header)
    print("-" * 120)

    for idx, r in enumerate(results, 1):
        src_short = r.source_title[:28] + ".." if len(r.source_title) > 30 else r.source_title
        tgt_short = r.target_title[:28] + ".." if len(r.target_title) > 30 else r.target_title
        margin_str = f"{r.profit_margin:.1f}%" if r.profit_margin is not None else "N/A"
        print(f"{idx:<4} | {src_short:<30} | {tgt_short:<30} | {r.vector_score:<6.3f} | {r.spec_score:<6.3f} | {r.final_score:<6.3f} | {r.llm_verdict:<4} | {margin_str:<8} | {r.risk_level.value:<4}")

    print("=" * 120)

    # 统计摘要
    high_profit = [r for r in results if r.profit_margin and r.profit_margin >= 25]
    low_risk = [r for r in results if r.risk_level.value == "低"]
    print(f"\n[摘要] 共 {len(results)} 个匹配对 | 毛利率>=25%: {len(high_profit)} 个 | 低风险: {len(low_risk)} 个")

    # 推荐机会（高利润 + 低风险 + LLM确认同款）
    recommended = [r for r in results
                   if r.profit_margin and r.profit_margin >= 20
                   and r.risk_level.value == "低"
                   and r.llm_verdict == "是"]
    if recommended:
        print(f"\n[推荐] 高利润低风险机会（共 {len(recommended)} 个）:")
        for r in recommended[:5]:
            print(f"  - {r.source_title[:30]} -> {r.target_title[:30]}  毛利率:{r.profit_margin:.1f}%  理由:{r.llm_reason}")


def print_match_details(results: List[MatchResult], top_n: int = 3) -> None:
    """输出 Top-N 匹配对的详细信息"""
    print(f"\n{'=' * 80}")
    print(f"Top {top_n} 匹配详情")
    print("=" * 80)
    for idx, r in enumerate(results[:top_n], 1):
        print(f"\n[{idx}] {r.source_title}")
        print(f"    <-> {r.target_title}")
        print(f"    价格: RMB {r.source_price} -> RMB {r.target_price}")
        print(f"    向量相似度: {r.vector_score:.4f}")
        print(f"    规格匹配度: {r.spec_score:.4f}")
        print(f"    最终得分:   {r.final_score:.4f}")
        print(f"    LLM判断:    {r.llm_verdict} (置信度: {r.llm_confidence:.2f})")
        print(f"    LLM理由:    {r.llm_reason}")
        if r.profit_margin is not None:
            print(f"    毛利率:     {r.profit_margin:.1f}%")
        print(f"    风险等级:   {r.risk_level.value}")
        if r.risk_reasons:
            for reason in r.risk_reasons:
                print(f"      - {reason}")


def main():
    parser = argparse.ArgumentParser(description="多平台选品侦察 Agent Demo")
    parser.add_argument("--taobao", required=True, help="淘宝商品 JSONL 文件路径")
    parser.add_argument("--pdd", required=True, help="拼多多商品 JSONL 文件路径")
    parser.add_argument("--top-n", type=int, default=5, help="显示详情的 Top-N 匹配对数量")
    parser.add_argument("--no-llm", action="store_true", help="不使用 LLM 复核（使用 Mock）")
    parser.add_argument("--api-key", type=str, default=None, help="通义千问 API Key（或设置 DASHSCOPE_API_KEY 环境变量）")
    parser.add_argument(
        "--push",
        type=str,
        default="markdown",
        help="推送通道：markdown / wechat / http（逗号分隔，默认 markdown）",
    )
    parser.add_argument("--webhook", type=str, default=None, help="Webhook URL（wechat/http 通道必填）")
    parser.add_argument("--report-dir", type=str, default="./reports", help="Markdown 报告输出目录（默认 ./reports）")
    parser.add_argument("--margin-threshold", type=float, default=25.0, help="毛利率过滤阈值 %%（默认 25）")
    parser.add_argument("--score-threshold", type=float, default=0.85, help="匹配分过滤阈值（默认 0.85）")
    parser.add_argument("--no-recommend", action="store_true", help="禁用方案生成（仅输出原始匹配）")
    args = parser.parse_args()

    print("=" * 80)
    print("多平台选品侦察 Agent Demo")
    print("=" * 80)

    # 1. 加载数据
    source_products = load_products(args.taobao)
    target_products = load_products(args.pdd)

    # 2. 同款匹配
    matches = match_products(
        source_products,
        target_products,
        api_key=args.api_key,
        use_llm=not args.no_llm,
    )

    # 3. 利润计算 + 风险评估
    src_map = {p.id: p for p in source_products}
    tgt_map = {p.id: p for p in target_products}

    for match in matches:
        src_p = src_map.get(match.source_product_id)
        tgt_p = tgt_map.get(match.target_product_id)
        if src_p and tgt_p:
            calculate_profit(match, src_p, tgt_p)
            assess_risk(match, src_p, tgt_p)

    # 4. 输出结果
    print_results_table(matches)
    print_match_details(matches, top_n=args.top_n)

    # 5. 方案生成与推送
    if not args.no_recommend:
        print("\n" + "=" * 80)
        print("生成推荐方案...")
        print("=" * 80)

        recommendations = filter_and_recommend(
            matches,
            src_map,
            tgt_map,
            margin_threshold=args.margin_threshold,
            score_threshold=args.score_threshold,
        )

        if not recommendations:
            print(f"[过滤] 无满足条件的推荐机会（毛利率≥{args.margin_threshold}%，匹配分≥{args.score_threshold}）")
        else:
            print(f"[过滤] 生成 {len(recommendations)} 条推荐方案")

            # 解析推送通道
            push_channels = [ch.strip() for ch in args.push.split(",")]
            metadata = {
                "generated_at": recommendations[0].generated_at if recommendations else "",
                "source_summary": f"淘宝({len(source_products)}) × 拼多多({len(target_products)})",
                "total_matches": len(matches),
                "margin_threshold": args.margin_threshold,
                "score_threshold": args.score_threshold,
            }

            # 执行推送
            for channel in push_channels:
                if channel == "markdown":
                    pusher = MarkdownReport(output_dir=args.report_dir)
                    pusher.push(recommendations, metadata)
                elif channel == "wechat":
                    if not args.webhook:
                        print("[错误] wechat 通道需要 --webhook 参数")
                        continue
                    pusher = WeChatWorkWebhook(webhook_url=args.webhook)
                    pusher.push(recommendations, metadata)
                elif channel == "http":
                    if not args.webhook:
                        print("[错误] http 通道需要 --webhook 参数")
                        continue
                    pusher = GenericHttpPush(url=args.webhook)
                    pusher.push(recommendations, metadata)
                else:
                    print(f"[警告] 未知推送通道：{channel}")

    print("\n[完成] Demo 运行结束。")


if __name__ == "__main__":
    main()
