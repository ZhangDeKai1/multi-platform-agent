"""
数据模型定义
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from enum import Enum


class Platform(str, Enum):
    TAOBAO = "taobao"
    PDD = "pdd"
    XIANYU = "xianyu"


class Product(BaseModel):
    """商品数据模型"""
    id: str = Field(description="商品唯一ID")
    platform: Platform = Field(description="所属平台")
    title: str = Field(description="商品标题")
    price: float = Field(description="当前售价（元）")
    original_price: Optional[float] = Field(default=None, description="原价（元）")
    image_url: str = Field(default="", description="主图URL")
    description: str = Field(default="", description="商品描述")
    specs: dict = Field(default_factory=dict, description="规格属性，如{'颜色':'黑色','尺寸':'XL'}")
    shop_name: str = Field(default="", description="店铺名称")
    shop_rating: float = Field(default=5.0, description="店铺评分（1-5）")
    shop_open_days: int = Field(default=365, description="开店天数")
    sales_7d: int = Field(default=0, description="近7天销量")
    category: str = Field(default="", description="商品类目")

    def get_text_for_embedding(self) -> str:
        """用于生成 Embedding 的文本：标题 + 描述"""
        return f"{self.title} {self.description}".strip()

    def get_specs_str(self) -> str:
        """规格属性的字符串表示"""
        if not self.specs:
            return "无"
        return "，".join(f"{k}:{v}" for k, v in self.specs.items())


class RiskLevel(str, Enum):
    LOW = "低"
    MEDIUM = "中"
    HIGH = "高"


class MatchResult(BaseModel):
    """匹配结果"""
    source_product_id: str = Field(description="源商品ID（淘宝）")
    target_product_id: str = Field(description="目标商品ID（拼多多/闲鱼）")
    source_title: str = Field(description="源商品标题")
    target_title: str = Field(description="目标商品标题")
    source_price: float = Field(description="源商品价格")
    target_price: float = Field(description="目标商品价格")
    vector_score: float = Field(description="向量相似度得分")
    spec_score: float = Field(description="规格匹配度得分")
    final_score: float = Field(description="最终匹配得分")
    llm_verdict: str = Field(description="LLM判断：是/否/不确定")
    llm_confidence: float = Field(description="LLM置信度（0-1）")
    llm_reason: str = Field(description="LLM判断理由")
    profit_margin: Optional[float] = Field(default=None, description="毛利率（%）")
    risk_level: RiskLevel = Field(default=RiskLevel.LOW, description="风险等级")
    risk_reasons: List[str] = Field(default_factory=list, description="风险原因列表")
