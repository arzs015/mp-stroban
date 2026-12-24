import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import Column, String, Integer, Text, JSON, DateTime
from app.database import Base

def get_wib_now():
    return datetime.now(ZoneInfo('Asia/Jakarta'))

class DiagnosticRunModel(BaseModel if False else object):
    pass

class DiagnosticRun(Base):
    __tablename__ = 'diagnostic_runs'

    run_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id = Column(String(255), nullable=False, index=True)
    created_by = Column(String(255), nullable=True)
    input_payload = Column(JSON, nullable=False)
    orchestrator_output = Column(JSON, nullable=True)
    specialist_outputs = Column(JSON, nullable=True)
    synthesized_output = Column(JSON, nullable=True)
    overall_health_score = Column(Integer, nullable=False, default=0)
    overall_status = Column(String(50), nullable=False, default='STABLE')
    created_at = Column(DateTime(timezone=True), default=get_wib_now, nullable=False)
