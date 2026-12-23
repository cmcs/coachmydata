"""
Grant or remove admin (sees every user's AI usage and Settings → Users).
Also done in Settings → Users; the first account on a fresh install is admin.

    python set_admin.py chris@example.com          # grant
    python set_admin.py chris@example.com --off    # remove
    python set_admin.py                            # list admins

In prod: docker exec -u app -w /app/backend coachmydata-app-1 python set_admin.py <email>
"""
import sys

from database import SessionLocal
from models import User


def main(argv):
    db = SessionLocal()
    try:
        if not argv:
            admins = db.query(User).filter(User.is_admin.is_(True)).all()
            print('\n'.join(u.email for u in admins) or 'no admins')
            return 0
        user = db.query(User).filter(User.email == argv[0]).first()
        if not user:
            print(f'no user {argv[0]}', file=sys.stderr)
            return 1
        user.is_admin = '--off' not in argv
        db.commit()
        print(f"{user.email}: {'admin' if user.is_admin else 'not admin'}")
        return 0
    finally:
        db.close()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
