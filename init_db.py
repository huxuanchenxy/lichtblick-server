import sys

from app.extensions import db
from app.models import *

from app import create_app

def main() -> int:
    app = create_app()
    with app.app_context():
        db.create_all()
    print("初始化完成")

    return 0

if __name__ == "__main__":
    
    sys.exit(main())