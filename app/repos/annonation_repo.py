import os
import time
import json

from app.db import db
from app.models import Annonation


class AnnonationRepo:
    def get_by_fileid(self, fileid):
        data = db.session.query(Annonation).filter(Annonation.fileid == fileid).all()
        return data
    
    def Insert(self, data):
        result = db.session.add(data)
        db.session.commit()
        return result
    
    def delete(self, id):
        result = db.session.query(Annonation).filter_by(id=id).delete()
        db.session.commit()
        return result

    def update(self, id, data):
        result = db.session.query(Annonation).filter_by(id=id).update(data)
        db.session.commit()
        return result
    
    
    
    
    