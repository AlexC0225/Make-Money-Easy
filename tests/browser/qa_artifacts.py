"""Optional, synthetic-only browser evidence for the acceptance run."""
import os
from pathlib import Path


def capture(page, name):
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    if folder := os.getenv('MME_QA_ARTIFACTS'):
        page.screenshot(path=Path(folder) / (name + '.png'), full_page=True, animations='disabled')
