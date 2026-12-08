"""Public financial news ingestion, validation, deduplication, and sentiment classification."""

from fx_trading_platform.news_intelligence.news_service import (
    NewsArticle,
    NewsFetchSummary,
    NewsIntelligenceService,
    NewsSourceSpec,
)

__all__ = [
    "NewsArticle",
    "NewsFetchSummary",
    "NewsIntelligenceService",
    "NewsSourceSpec",
]
