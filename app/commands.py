import click
from flask_sqlalchemy import SQLAlchemy
from .db import db
from app.models import *

from flask import current_app


@click.command('init-db')
@click.option('--drop', is_flag=True, help='Create after drop.')  # 设置选项
def init_db_command(drop):
    """Initialize the database."""
    if drop:  # 判断是否输入了选项
        db.drop_all()
    db.create_all()
    click.echo('Initialized database.')  # 输出提示信息

def init_command(app):
    app.cli.add_command(init_db_command)
