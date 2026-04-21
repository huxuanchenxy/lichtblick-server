import os
import time
import json

from app.db import db
from app.models import Options, Skill


class OtherRepo:
    def get_Objects(self):
        data = db.session.query(Options).filter(Options.fieldName == "caozuowuti").all()
        return data
    
    def get_Targets(self):
        data = db.session.query(Options).filter(Options.fieldName == "caozuomubiao").all()
        return data
    
    def get_Skills(self):
        data = db.session.query(Skill).filter(Skill.isDeleted == 0).all()
        return data
    

    
    
    
    
    