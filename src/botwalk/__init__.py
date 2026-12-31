"""Click through every button of an aiogram 3 bot and report what is broken."""

__version__ = "0.1.0"

from .crawler import Crawler, Issue, Report, Step, crawl
from .report import to_json, to_mermaid, to_text

__all__ = ["Crawler", "Issue", "Report", "Step", "crawl", "to_json", "to_mermaid", "to_text"]
