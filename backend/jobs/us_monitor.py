"""Only public ticker symbols leave the local workspace."""
import logging

from backend.config import get_settings
from backend.db.session import get_session_factory
from backend.services.accounts.auth_service import AuthService
from backend.services.portfolio.research_scope import positions, us_watch

logger = logging.getLogger(__name__)


def run_us_monitor():
    if not get_settings().personal_access_enabled:
        return
    with get_session_factory()() as db:
        user = AuthService(db).local_owner()
        if not user:
            return
        symbols = us_watch(db, user.id)
    from backend.services.market.us_monitor import refresh_us_monitor
    symbols.update(code for currency, code in (positions() or ()) if currency == 'USD')
    try:
        refresh_us_monitor(sorted(symbols))
    except (OSError, ValueError):
        logger.warning('US market cache refresh unavailable; preserving previous snapshot.')
