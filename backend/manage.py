"""Local operator commands; credentials never enter command arguments or logs."""
import argparse
import getpass
import sys

from backend.db.session import create_db_and_tables, get_session_factory
from backend.schemas.user import UserCreate
from backend.services.accounts.user_service import UserService, UserServiceError
from backend.services.backtests.legacy_backtest_ownership import assign_legacy_backtests


def main():
    parser = argparse.ArgumentParser(description='Manage fixed workspace credentials locally.')
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('create-owner', help='Initialize an empty workspace.')
    create.add_argument('--username', required=True)
    create.add_argument('--email', required=True)
    reset = commands.add_parser('set-password', help='Initialize/reset credentials; revoke sessions and preserve member role/status.')
    reset.add_argument('--login', required=True)
    recover = commands.add_parser('assign-legacy-backtests', help='Assign only result IDs whose original owner was independently verified.')
    recover.add_argument('--login', required=True)
    recover.add_argument('--result-ids', type=int, nargs='+', required=True)
    recover.add_argument('--evidence', required=True, help='How the original ownership was verified (no passwords).')
    args = parser.parse_args()
    if args.command == 'assign-legacy-backtests':
        create_db_and_tables()
        try:
            with get_session_factory()() as db:
                assign_legacy_backtests(db, login=args.login, result_ids=args.result_ids, evidence=args.evidence)
                db.commit()
        except ValueError as exc:
            parser.error(str(exc))
        print('Verified legacy ownership assigned. Original result values retained.')
        return
    if not sys.stdin.isatty():
        parser.error('Run in an interactive terminal; passwords cannot be supplied through stdin or arguments.')
    password = getpass.getpass('New password (15-128 characters): ')
    if password != getpass.getpass('Repeat password: '):
        parser.error('Passwords do not match.')
    create_db_and_tables()
    try:
        with get_session_factory()() as db:
            service = UserService(db)
            if args.command == 'create-owner':
                service.create_user(UserCreate(username=args.username, email=args.email), password)
            else:
                service.initialize_credentials(args.login, password)
            db.commit()
    except (UserServiceError, ValueError) as exc:
        parser.error(str(exc))
    print('Credentials saved. Existing ledger retained; previous sessions revoked on password reset.')


if __name__ == '__main__':
    main()
