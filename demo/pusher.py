"""
推送通道模块 - 将推荐方案以不同形式推送给卖家
支持:Markdown 本地报告 / 企业微信 Webhook / 通用 HTTP POST
"""
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import List, Protocol, Dict, Any, Optional
import requests

from models import Recommendation, ActionStrategy


class PushChannel(Protocol):
    """所有推送通道的统一抽象"""

    def push(self, recommendations: List[Recommendation], metadata: Dict[str, Any]) -> bool:
        """
        推送推荐方案

        Args:
            recommendations: 推荐方案列表
            metadata: 元信息(生成时间、数据源统计等)

        Returns:
            True 成功,False 失败
        """
        ...


class MarkdownReport:
    """Markdown 本地报告"""

    def __init__(self, output_dir: str = "./reports"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def push(self, recommendations: List[Recommendation], metadata: Dict[str, Any]) -> bool:
        """生成 Markdown 报告并保存到本地"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = self.output_dir / f"report_{timestamp}.md"

        content = self._render_markdown(recommendations, metadata)

        try:
            with open(filename, "w", encoding="utf-8") as f:
                f.write(content)
            print(f"[推送] Markdown 报告已保存: {filename}")
            return True
        except Exception as e:
            print(f"[推送] Markdown 报告保存失败: {e}")
            return False

    def _render_markdown(self, recs: List[Recommendation], meta: Dict[str, Any]) -> str:
        """渲染 Markdown 内容"""
        lines = []

        # 标题
        lines.append("# 跨平台选品侦察报告")
        lines.append(f"生成时间: {meta.get('generated_at', datetime.now().isoformat())}")
        lines.append(f"数据源: {meta.get('source_summary', 'N/A')}")
        lines.append("")

        # 摘要
        stockpile_count = sum(1 for r in recs if r.action_plan.strategy == ActionStrategy.STOCKPILE)
        dropship_count = len(recs) - stockpile_count
        avg_margin = sum(r.match.profit_margin or 0 for r in recs) / len(recs) if recs else 0

        lines.append("## 摘要")
        lines.append(f"- 匹配对总数: {meta.get('total_matches', 'N/A')}")
        lines.append(f"- 推荐机会: {len(recs)}(囤货 {stockpile_count} / 代发 {dropship_count})")
        lines.append(f"- 平均毛利率: {avg_margin:.1f}%")
        lines.append("")

        # 推荐机会详情
        if recs:
            lines.append("## 推荐机会")
            lines.append("")

            for idx, rec in enumerate(recs, 1):
                strategy_label = "囤货" if rec.action_plan.strategy == ActionStrategy.STOCKPILE else "代发"
                lines.append(f"### {idx}. [{strategy_label}] {rec.match.source_title}")
                lines.append("")

                # 商品信息表格
                lines.append("| 项 | 销售端 | 采购端 |")
                lines.append("|---|---|---|")
                lines.append(f"| 平台 | {rec.source_product.platform.value} | {rec.target_product.platform.value} |")
                lines.append(f"| 商品ID | {rec.source_product.id} | {rec.target_product.id} |")
                lines.append(f"| 价格 | ¥{rec.source_product.price} | ¥{rec.target_product.price} |")
                lines.append(f"| 店铺 | {rec.source_product.shop_name} | {rec.target_product.shop_name}({rec.target_product.shop_rating}分, {rec.target_product.shop_open_days}天) |")
                lines.append(f"| 7日销量 | {rec.source_product.sales_7d} | {rec.target_product.sales_7d} |")
                lines.append("")

                # 利润与风险
                lines.append(f"- **利润**: 单件毛利 ¥{rec.action_plan.per_unit_profit:.2f} / 毛利率 {rec.match.profit_margin:.1f}%")
                lines.append(f"- **风险**: {rec.match.risk_level.value}")
                if rec.match.risk_reasons:
                    for reason in rec.match.risk_reasons:
                        lines.append(f"  - {reason}")
                lines.append("")

                # 行动方案
                lines.append(f"- **行动方案**:")
                lines.append(f"  - 策略: {rec.action_plan.strategy.value}")
                lines.append(f"  - 理由: {rec.action_plan.reason}")
                if rec.action_plan.strategy == ActionStrategy.STOCKPILE:
                    lines.append(f"  - 建议首批量: {rec.action_plan.suggested_batch_qty} 件(7天周转)")
                    lines.append(f"  - 首批投入: ¥{rec.action_plan.estimated_batch_cost:.2f}")
                    lines.append(f"  - 预期日销: {rec.action_plan.estimated_daily_sales} 件")
                    if rec.action_plan.payback_days:
                        lines.append(f"  - 回本周期: 约 {rec.action_plan.payback_days} 天")
                else:
                    lines.append(f"  - 预期日销: {rec.action_plan.estimated_daily_sales} 件")
                lines.append("")
                lines.append("---")
                lines.append("")

        else:
            lines.append("## 推荐机会")
            lines.append("")
            lines.append("本期无推荐机会。")
            lines.append("")

        # 风险提示
        lines.append("## 风险提示")
        lines.append("本报告由 AI 生成,仅供决策参考。品牌侵权、平台政策变化、价格波动等风险需人工复核。")
        lines.append(f"系统过滤阈值: 毛利率 ≥ {meta.get('margin_threshold', 25)}% / 匹配分 ≥ {meta.get('score_threshold', 0.85)} / 风险非高 / LLM 确认同款")

        return "\n".join(lines)


class WeChatWorkWebhook:
    """企业微信机器人 Webhook"""

    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url

    def push(self, recommendations: List[Recommendation], metadata: Dict[str, Any]) -> bool:
        """推送 Markdown 消息到企业微信"""
        # 企业微信 Markdown 单条限制 4096 字节,需分片
        full_content = self._render_summary(recommendations, metadata)

        # 简单分片:按推荐机会切分
        chunks = self._split_content(full_content, max_bytes=4000)

        success_count = 0
        for chunk in chunks:
            if self._send_single(chunk):
                success_count += 1
            time.sleep(0.5)  # 避免频率限制

        return success_count == len(chunks)

    def _render_summary(self, recs: List[Recommendation], meta: Dict[str, Any]) -> str:
        """渲染摘要(企业微信 Markdown 格式)"""
        lines = []
        lines.append(f"# 选品机会推送")
        lines.append(f"**时间**: {meta.get('generated_at', datetime.now().isoformat())}")
        lines.append(f"**数据源**: {meta.get('source_summary', 'N/A')}")
        lines.append("")

        stockpile_count = sum(1 for r in recs if r.action_plan.strategy == ActionStrategy.STOCKPILE)
        dropship_count = len(recs) - stockpile_count

        lines.append(f"**推荐**: {len(recs)} 个(囤货 {stockpile_count} / 代发 {dropship_count})")
        lines.append("")

        # Top-5 机会
        for idx, rec in enumerate(recs[:5], 1):
            strategy = "囤货" if rec.action_plan.strategy == ActionStrategy.STOCKPILE else "代发"
            title_short = rec.match.source_title[:20] + "..." if len(rec.match.source_title) > 20 else rec.match.source_title
            lines.append(f"{idx}. [{strategy}] {title_short}")
            lines.append(f"   毛利率 {rec.match.profit_margin:.1f}% / 单件 ¥{rec.action_plan.per_unit_profit:.0f}")

        if len(recs) > 5:
            lines.append(f"\n... 还有 {len(recs) - 5} 个机会,详见完整报告")

        return "\n".join(lines)

    def _split_content(self, content: str, max_bytes: int) -> List[str]:
        """按字节长度分片"""
        encoded = content.encode("utf-8")
        if len(encoded) <= max_bytes:
            return [content]

        # 简单按行切分
        lines = content.split("\n")
        chunks = []
        current_chunk = []
        current_size = 0

        for line in lines:
            line_bytes = len(line.encode("utf-8")) + 1  # +1 for newline
            if current_size + line_bytes > max_bytes and current_chunk:
                chunks.append("\n".join(current_chunk))
                current_chunk = []
                current_size = 0
            current_chunk.append(line)
            current_size += line_bytes

        if current_chunk:
            chunks.append("\n".join(current_chunk))

        return chunks

    def _send_single(self, content: str) -> bool:
        """发送单条消息"""
        payload = {
            "msgtype": "markdown",
            "markdown": {
                "content": content
            }
        }

        for attempt in range(3):
            try:
                resp = requests.post(self.webhook_url, json=payload, timeout=10)
                if resp.status_code == 200:
                    result = resp.json()
                    if result.get("errcode") == 0:
                        print(f"[推送] 企业微信消息发送成功")
                        return True
                    else:
                        print(f"[推送] 企业微信返回错误: {result}")
                else:
                    print(f"[推送] 企业微信 HTTP {resp.status_code}")
            except Exception as e:
                print(f"[推送] 企业微信发送异常: {e}")
                time.sleep(2 ** attempt)

        return False


class GenericHttpPush:
    """通用 HTTP POST(JSON payload)"""

    def __init__(self, url: str, headers: Optional[Dict[str, str]] = None):
        self.url = url
        self.headers = headers or {"Content-Type": "application/json"}

    def push(self, recommendations: List[Recommendation], metadata: Dict[str, Any]) -> bool:
        """推送 JSON payload 到指定 URL"""
        payload = {
            "metadata": metadata,
            "recommendations": [self._serialize_recommendation(rec) for rec in recommendations]
        }

        for attempt in range(3):
            try:
                resp = requests.post(self.url, json=payload, headers=self.headers, timeout=10)
                if resp.status_code in (200, 201, 202):
                    print(f"[推送] HTTP POST 成功: {self.url}")
                    return True
                else:
                    print(f"[推送] HTTP POST 失败: {resp.status_code} {resp.text}")
            except Exception as e:
                print(f"[推送] HTTP POST 异常: {e}")
                time.sleep(2 ** attempt)

        return False

    def _serialize_recommendation(self, rec: Recommendation) -> Dict[str, Any]:
        """序列化为 JSON 兼容的 dict"""
        return {
            "match": {
                "source_product_id": rec.match.source_product_id,
                "target_product_id": rec.match.target_product_id,
                "source_title": rec.match.source_title,
                "target_title": rec.match.target_title,
                "source_price": rec.match.source_price,
                "target_price": rec.match.target_price,
                "final_score": rec.match.final_score,
                "profit_margin": rec.match.profit_margin,
                "risk_level": rec.match.risk_level.value,
                "llm_verdict": rec.match.llm_verdict,
            },
            "action_plan": {
                "strategy": rec.action_plan.strategy.value,
                "reason": rec.action_plan.reason,
                "suggested_batch_qty": rec.action_plan.suggested_batch_qty,
                "estimated_daily_sales": rec.action_plan.estimated_daily_sales,
                "payback_days": rec.action_plan.payback_days,
                "estimated_batch_cost": rec.action_plan.estimated_batch_cost,
                "per_unit_profit": rec.action_plan.per_unit_profit,
            },
            "generated_at": rec.generated_at,
        }
