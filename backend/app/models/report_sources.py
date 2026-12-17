from sqlalchemy import Column, BigInteger, String, Boolean, ForeignKey
from app.database import Base


class ReportSource(Base):
    __tablename__ = "report_sources"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    primaryid = Column(BigInteger, ForeignKey("demographics.primaryid"), nullable=False)
    caseid = Column(BigInteger, nullable=False)
    rpsr_cod = Column(String(20))
    source_quarter = Column(String(20), nullable=False)
    is_superseded = Column(Boolean, server_default="false", nullable=False, default=False)
