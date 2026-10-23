"""Local operator commands; credentials never enter command arguments or logs."""
import argparse
import getpass
import sys

from app.db.session import create_db_and_tables, get_session_factory
from app.schemas.user import UserCreate
from app.services.user_service import UserService, UserServiceError


def main():
    parser = argparse.ArgumentParser(description='Manage fixed workspace credentials locally.')
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('create-owner', help='Initialize an empty workspace.')
    create.add_argument('--username', required=True)
    create.add_argument('--email', required=True)
    reset = commands.add_parser('set-password', help='Initialize/reset the existing owner; revoke all sessions.')
    reset.add_argument('--login', required=True)
    args = parser.parse_args()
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
