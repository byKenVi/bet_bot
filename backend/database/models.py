"""
Modèles SQLAlchemy pour le système de paris sportifs IA.
Couvre les 3 phases : entraînement, simulation, argent réel.
"""
from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import (
    BigInteger, Boolean, Column, DateTime, Enum, Float,
    ForeignKey, Integer, String, Text, UniqueConstraint, create_engine
)
from sqlalchemy.orm import DeclarativeBase, relationship
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    pass


class BetMode(str, PyEnum):
    FICTIF = "fictif"
    REEL = "reel"


class BetStatus(str, PyEnum):
    PENDING = "pending"
    WON = "won"
    LOST = "lost"
    VOID = "void"


class MatchStatus(str, PyEnum):
    SCHEDULED = "scheduled"
    LIVE = "live"
    FINISHED = "finished"
    POSTPONED = "postponed"
    CANCELLED = "cancelled"


class SystemPhase(str, PyEnum):
    PHASE_1 = "phase_1"   # Compétitions de transition
    PHASE_2 = "phase_2"   # Simulation championnats majeurs
    PHASE_3 = "phase_3"   # Argent réel


class Match(Base):
    __tablename__ = "matches"

    id = Column(Integer, primary_key=True, index=True)
    api_match_id = Column(Integer, unique=True, nullable=True, index=True)
    home_team = Column(String(100), nullable=False)
    away_team = Column(String(100), nullable=False)
    league = Column(String(100), nullable=False)
    competition_phase = Column(Enum(SystemPhase), nullable=False, default=SystemPhase.PHASE_1)
    match_date = Column(DateTime, nullable=False, index=True)
    status = Column(Enum(MatchStatus), nullable=False, default=MatchStatus.SCHEDULED)
    score_home = Column(Integer, nullable=True)
    score_away = Column(Integer, nullable=True)
    season = Column(String(20), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    odds = relationship("Odds", back_populates="match", cascade="all, delete-orphan")
    predictions = relationship("Prediction", back_populates="match", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Match {self.home_team} vs {self.away_team} ({self.match_date})>"


class Odds(Base):
    __tablename__ = "odds"

    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(Integer, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False, index=True)
    bookmaker = Column(String(50), nullable=False, default="api_football")
    # market: 1x2, over_under_2_5, btts
    market = Column(String(50), nullable=False)
    # outcome: home, draw, away, over, under, yes, no
    outcome = Column(String(20), nullable=False)
    odd_value = Column(Float, nullable=False)
    scraped_at = Column(DateTime, server_default=func.now())

    match = relationship("Match", back_populates="odds")

    __table_args__ = (
        UniqueConstraint("match_id", "bookmaker", "market", "outcome", name="uq_odds_match_market"),
    )


class Prediction(Base):
    __tablename__ = "predictions"

    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(Integer, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False, index=True)
    model_version = Column(String(30), nullable=False)
    # outcome: home, draw, away, over, under, btts_yes, btts_no
    outcome = Column(String(20), nullable=False)
    market = Column(String(50), nullable=False)
    prob_ai = Column(Float, nullable=False)
    prob_implied = Column(Float, nullable=False)
    edge = Column(Float, nullable=False)
    # Métriques Poisson
    lambda_home = Column(Float, nullable=True)
    lambda_away = Column(Float, nullable=True)
    # Métriques XGBoost
    xgb_confidence = Column(Float, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    match = relationship("Match", back_populates="predictions")
    bets = relationship("Bet", back_populates="prediction", cascade="all, delete-orphan")


class Bet(Base):
    __tablename__ = "bets"

    id = Column(Integer, primary_key=True, index=True)
    prediction_id = Column(Integer, ForeignKey("predictions.id", ondelete="CASCADE"), nullable=False, index=True)
    # Type: simple ou combined
    bet_type = Column(String(20), nullable=False, default="simple")
    stake = Column(Float, nullable=False)
    odd = Column(Float, nullable=False)
    # Cote réelle obtenue en Phase 3
    odd_real = Column(Float, nullable=True)
    expected_value = Column(Float, nullable=False)
    status = Column(Enum(BetStatus), nullable=False, default=BetStatus.PENDING)
    profit_loss = Column(Float, nullable=True)
    mode = Column(Enum(BetMode), nullable=False, default=BetMode.FICTIF)
    placed_at = Column(DateTime, server_default=func.now())
    settled_at = Column(DateTime, nullable=True)
    # En Phase 3 : confirmé manuellement par l'utilisateur
    confirmed_by_user = Column(Boolean, default=False)
    phase = Column(Enum(SystemPhase), nullable=False, default=SystemPhase.PHASE_1)

    prediction = relationship("Prediction", back_populates="bets")

    # Référence pour les combinés (self-referential)
    combined_bets = relationship(
        "CombinedBet",
        foreign_keys="CombinedBet.bet_id",
        back_populates="bet",
        cascade="all, delete-orphan"
    )


class CombinedBet(Base):
    """Lie deux paris simples dans un combiné 2 sélections."""
    __tablename__ = "combined_bets"

    id = Column(Integer, primary_key=True, index=True)
    bet_id = Column(Integer, ForeignKey("bets.id", ondelete="CASCADE"), nullable=False)
    related_bet_id = Column(Integer, ForeignKey("bets.id", ondelete="CASCADE"), nullable=False)
    combined_odd = Column(Float, nullable=False)
    combined_stake = Column(Float, nullable=False)
    status = Column(Enum(BetStatus), nullable=False, default=BetStatus.PENDING)
    profit_loss = Column(Float, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    bet = relationship("Bet", foreign_keys=[bet_id], back_populates="combined_bets")


class BankrollHistory(Base):
    __tablename__ = "bankroll_history"

    id = Column(Integer, primary_key=True, index=True)
    date = Column(DateTime, nullable=False, index=True)
    balance = Column(Float, nullable=False)
    daily_pnl = Column(Float, nullable=False, default=0.0)
    mode = Column(Enum(BetMode), nullable=False, default=BetMode.FICTIF)
    phase = Column(Enum(SystemPhase), nullable=False, default=SystemPhase.PHASE_1)
    created_at = Column(DateTime, server_default=func.now())


class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id = Column(Integer, primary_key=True, index=True)
    season = Column(String(20), nullable=False)
    league = Column(String(100), nullable=False)
    total_bets = Column(Integer, nullable=False, default=0)
    wins = Column(Integer, nullable=False, default=0)
    losses = Column(Integer, nullable=False, default=0)
    voids = Column(Integer, nullable=False, default=0)
    roi = Column(Float, nullable=False, default=0.0)
    total_stake = Column(Float, nullable=False, default=0.0)
    total_profit = Column(Float, nullable=False, default=0.0)
    max_drawdown = Column(Float, nullable=False, default=0.0)
    win_rate = Column(Float, nullable=False, default=0.0)
    avg_edge = Column(Float, nullable=False, default=0.0)
    avg_odd = Column(Float, nullable=False, default=0.0)
    generated_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("season", "league", name="uq_backtest_season_league"),
    )


class PhaseConfig(Base):
    """Configuration et état courant du système."""
    __tablename__ = "phase_config"

    id = Column(Integer, primary_key=True, index=True)
    current_phase = Column(Enum(SystemPhase), nullable=False, default=SystemPhase.PHASE_1)
    phase_2_start_date = Column(DateTime, nullable=True)
    phase_2_end_date = Column(DateTime, nullable=True)
    phase_3_activated = Column(Boolean, default=False)
    phase_3_activation_date = Column(DateTime, nullable=True)
    # Critères Phase 2 pour déclenchement Phase 3
    phase2_roi = Column(Float, nullable=True)
    phase2_win_rate = Column(Float, nullable=True)
    phase2_max_drawdown = Column(Float, nullable=True)
    initial_bankroll_fictif = Column(Float, nullable=False, default=10000.0)
    current_bankroll_fictif = Column(Float, nullable=False, default=10000.0)
    initial_bankroll_reel = Column(Float, nullable=True)
    current_bankroll_reel = Column(Float, nullable=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


def create_tables(database_url: str):
    """Crée toutes les tables en base."""
    engine = create_engine(database_url)
    Base.metadata.create_all(bind=engine)
    return engine
