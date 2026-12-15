"""Offline privacy administration (run from the repository root)."""
import argparse
import getpass
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from config import DATA_DIR
    from core import auth, backup, privacy
    from contextlib import closing
    import sqlite3

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['inventory', 'purge'])
    parser.add_argument('--username', default='admin')
    parser.add_argument('--scope', choices=[*privacy.SCOPES, 'chat-attachments'])
    age = parser.add_mutually_exclusive_group()
    age.add_argument('--older-than-days', type=int)
    age.add_argument('--all', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--confirm', action='store_true')
    args = parser.parse_args()
    if args.command == 'purge' and (not args.scope or (args.older_than_days is None and not args.all)):
        parser.error('purge requires --scope and --older-than-days or --all')
    if args.command == 'inventory' and (args.scope or args.older_than_days is not None or args.all or args.confirm):
        parser.error('inventory does not accept deletion options')
    before = privacy.cutoff(args.older_than_days) if args.older_than_days is not None else None
    db_path = privacy.existing_db(DATA_DIR, 'auth.sqlite3')
    if db_path is None:
        raise RuntimeError('No administrator database in the selected UKP_DATA_DIR')
    password = getpass.getpass('Administrator password: ')
    with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True)) as db:
        row = db.execute("SELECT password_hash FROM users WHERE username=? AND role='Administrator' AND disabled=0", (args.username,)).fetchone()
        if not row or not auth.verify(password, row[0]):
            raise RuntimeError('Administrator credentials rejected')
    backup.ensure_offline()
    if backup.running_tasks():
        raise RuntimeError('Running tasks found; recover or stop them before offline maintenance')
    if args.command == 'inventory':
        result = privacy.inventory(DATA_DIR)
    elif args.confirm:
        with backup.maintenance_gate('privacy-purge'):
            backup.ensure_offline()
            if backup.running_tasks():
                raise RuntimeError('Running tasks found')
            result = privacy.purge(DATA_DIR, args.scope, before, execute=True)
    else:
        result = privacy.purge(DATA_DIR, args.scope, before)
    print(json.dumps({'data_dir': str(DATA_DIR), 'operation': args.command,
                      'scope': args.scope, 'before_utc': before,
                      'executed': bool(args.confirm), 'counts': result}, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError) as exc:
        print(f'STOP: {exc}', file=sys.stderr)
        sys.exit(1)
