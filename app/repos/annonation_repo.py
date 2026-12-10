import os
import time
import json

from app.extensions import db
from app.models import Annonation, AnnonationNew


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

class AnnonationRepoNew:
    def get_by_fileid(self, fileid):
        data = db.session.query(AnnonationNew).filter(AnnonationNew.fileid == fileid).all()
        return data
    
    def get_by_fileids(self, fileids):
        data = db.session.query(AnnonationNew).filter(AnnonationNew.fileid.in_(fileids)).all()
        return data
    
    def Insert(self, data):
        result = db.session.add(data)
        db.session.commit()
        return result
    
    def delete(self, id):
        result = db.session.query(AnnonationNew).filter_by(id=id).delete()
        db.session.commit()
        return result

    def update(self, id, data):
        result = db.session.query(AnnonationNew).filter_by(id=id).update(data)
        db.session.commit()
        return result
    
    
    
    
    