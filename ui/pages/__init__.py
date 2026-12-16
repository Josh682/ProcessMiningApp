"""UI pages package for Process Mining Studio."""

from ui.pages.case_explorer_page import CaseExplorerPage
from ui.pages.comparison_page import ModelComparisonPage
from ui.pages.discovery_page import DiscoveryPage
from ui.pages.filter_page import FilterBuilderPage
from ui.pages.overview_page import OverviewPage

__all__ = [
    "OverviewPage",
    "DiscoveryPage",
    "ModelComparisonPage",
    "CaseExplorerPage",
    "FilterBuilderPage",
]
