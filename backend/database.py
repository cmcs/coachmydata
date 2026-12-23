"""
Database configuration and session management
"""
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import os

from paths import default_database_url

# Use database URL from environment, else derive it from DATA_DIR (paths.py).
DATABASE_URL = os.getenv('DATABASE_URL') or default_database_url()

# Create engine
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith('sqlite') else {}
)

# Create session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base class for models
Base = declarative_base()

def get_db():
    """Get database session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db():
    """Initialize database - create all tables"""
    from models import User, UserSettings, TrainingPlan, TrainingWorkout, \
                       Conversation, Message, PersonalRecord, SyncJob
    Base.metadata.create_all(bind=engine)
    print("✅ Database initialized")
