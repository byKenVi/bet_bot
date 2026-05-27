"""
Point d'entrée FastAPI + APScheduler.
Orchestre les tâches planifiées, expose l'API REST et les WebSockets.
"""
import os
import pickle
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from loguru import logger
from pydantic import BaseModel
from sqlalchemy import create_engine, desc, func
from sqlalchemy.orm import Session, sessionmaker

from backend.database.models import (
    BacktestResult, BankrollHistory, Bet, BetMode, BetStatus,
    Match, MatchStatus, Odds, PhaseConfig, Prediction, SystemPhase, create_tables
)
from backend.models.kelly import KellyCalculator
from backend.models.poisson import DixonColesPoisson
from backend.models.xgboost_model import XGBoostPredictor
from backend.services.backtest import BacktestEngine
from backend.services.bet_engine import BetEngine
from backend.services.notifications import NotificationService
from backend.services.phase_manager import PhaseManager
from backend.services.scraper import APIFootballScraper, MAJOR_LEAGUES, PHASE_1_LEAGUES

# ── Configuration ──────────────────────────────────────────────────────────────

DATABASE_URL = os.environ["DATABASE_URL"]
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=5)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# ── Modèles globaux (chargés une fois au démarrage) ───────────────────────────

poisson_model = DixonColesPoisson()
xgb_model = XGBoostPredictor()
kelly_calc = KellyCalculator()
notifications = NotificationService()
scraper = APIFootballScraper()
phase_mgr = PhaseManager(scraper=scraper)
bet_engine = BetEngine(poisson_model, xgb_model, kelly_calc, notifications)
backtest_engine = BacktestEngine(poisson_model, xgb_model, kelly_calc)

# ── Scheduler ─────────────────────────────────────────────────────────────────

scheduler = AsyncIOScheduler(timezone="UTC")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ── Tâches planifiées ──────────────────────────────────────────────────────────

async def task_daily_analysis():
    """Tâche principale : analyse quotidienne à 10h UTC."""
    logger.info("=== Analyse quotidienne démarrée ===")
    db = SessionLocal()
    try:
        config = phase_mgr.get_config(db)

        # 1. Vérifier transition de phase
        transition = await phase_mgr.check_phase_transition(db)
        if transition == "phase_2":
            await notifications.notify_phase2_activated(list(MAJOR_LEAGUES.keys()))

        # 2. Scraper les matchs du jour
        phase = config.current_phase.value
        leagues = PHASE_1_LEAGUES if phase == "phase_1" else MAJOR_LEAGUES
        fixtures_raw = await scraper.get_today_fixtures(phase)

        # 3. Synchroniser en base
        new_matches = []
        for raw in fixtures_raw:
            parsed = scraper.parse_fixture(raw)
            existing = db.query(Match).filter_by(api_match_id=parsed["api_match_id"]).first()
            if not existing and parsed.get("api_match_id"):
                m = Match(**parsed, competition_phase=SystemPhase(phase))
                db.add(m)
                db.flush()
                new_matches.append(m)

        db.commit()
        logger.info(f"Nouveaux matchs synchronisés : {len(new_matches)}")

        # 4. Récupérer cotes pour les matchs scheduled d'aujourd'hui
        today_matches = db.query(Match).filter(
            Match.status == MatchStatus.SCHEDULED,
            func.date(Match.match_date) == date.today(),
        ).all()

        for m in today_matches:
            if scraper.remaining_quota < 2:
                break
            if m.api_match_id:
                raw_odds = await scraper.get_odds(m.api_match_id)
                parsed_odds = scraper.parse_odds(raw_odds, m.id)
                for o in parsed_odds:
                    exists = db.query(Odds).filter_by(
                        match_id=m.id, market=o["market"], outcome=o["outcome"]
                    ).first()
                    if not exists:
                        db.add(Odds(**o))
                db.commit()

        # 5. Récupérer historique pour features
        history = _get_history_for_features(db)

        # 6. Calculer paris recommandés
        all_candidates = []
        for m in today_matches:
            odds_list = db.query(Odds).filter_by(match_id=m.id).all()
            candidates = bet_engine.analyze_match(m, odds_list, history)
            all_candidates.extend(candidates)

        bets_today = db.query(Bet).filter(
            func.date(Bet.placed_at) == date.today()
        ).count()

        selected = bet_engine.select_bets(all_candidates, config.current_bankroll_fictif, bets_today)

        if selected:
            saved = bet_engine.save_bets(db, selected, config)

            # Notifications
            for c in selected:
                if config.current_phase == SystemPhase.PHASE_3 and config.phase_3_activated:
                    await notifications.notify_phase3_bet(
                        c.home_team, c.away_team, c.league,
                        c.market, c.outcome, c.edge, c.odd,
                        c.stake_result.stake if c.stake_result else 200,
                        config.current_bankroll_reel or 0,
                    )
                else:
                    await notifications.notify_new_bet(
                        c.home_team, c.away_team, c.league,
                        c.market, c.outcome, c.edge, c.odd,
                        c.stake_result.stake if c.stake_result else 200,
                        config.current_bankroll_fictif,
                        phase,
                    )
        else:
            logger.info("Aucun pari sélectionné aujourd'hui (edge insuffisant)")

    except Exception as e:
        logger.error(f"Erreur analyse quotidienne : {e}", exc_info=True)
    finally:
        db.close()


async def task_settle_bets():
    """Règle les paris des matchs terminés (toutes les heures)."""
    db = SessionLocal()
    try:
        finished = db.query(Match).filter(
            Match.status == MatchStatus.FINISHED,
            Match.score_home.isnot(None),
        ).all()

        total_pnl = 0.0
        for m in finished:
            settled = bet_engine.settle_bets(db, m)
            for bet in settled:
                pnl = bet.profit_loss or 0
                total_pnl += pnl
                config = phase_mgr.get_config(db)
                mode = BetMode.REEL if config.current_phase == SystemPhase.PHASE_3 else BetMode.FICTIF
                phase_mgr.update_bankroll(db, pnl, mode)

                pred = bet.prediction
                if pred:
                    pm = db.query(Match).filter_by(id=pred.match_id).first()
                    if pm:
                        await notifications.notify_bet_result(
                            pm.home_team, pm.away_team,
                            pred.market, pred.outcome,
                            bet.status == BetStatus.WON,
                            pnl,
                            config.current_bankroll_fictif,
                            bet.odd, bet.stake,
                        )

        if total_pnl != 0:
            logger.info(f"Règlement terminé. P&L total : {total_pnl:+.0f} CFA")

    except Exception as e:
        logger.error(f"Erreur règlement paris : {e}", exc_info=True)
    finally:
        db.close()


async def task_sync_live_scores():
    """Synchronise les scores des matchs en cours (toutes les 10 min)."""
    db = SessionLocal()
    try:
        live_matches = db.query(Match).filter(
            Match.status.in_([MatchStatus.SCHEDULED, MatchStatus.LIVE]),
            Match.match_date <= datetime.utcnow() + timedelta(hours=3),
            Match.match_date >= datetime.utcnow() - timedelta(hours=4),
        ).all()

        for m in live_matches:
            if not m.api_match_id or scraper.remaining_quota < 1:
                continue
            fixtures = await scraper.get_fixtures(
                0, 2025, status="LIVE,FT",
            )
            for raw in fixtures:
                if raw.get("fixture", {}).get("id") == m.api_match_id:
                    parsed = scraper.parse_fixture(raw)
                    m.status = MatchStatus(parsed["status"])
                    m.score_home = parsed["score_home"]
                    m.score_away = parsed["score_away"]
                    break
        db.commit()

    except Exception as e:
        logger.error(f"Erreur sync scores : {e}", exc_info=True)
    finally:
        db.close()


async def task_daily_summary():
    """Résumé quotidien à 22h UTC."""
    db = SessionLocal()
    try:
        config = phase_mgr.get_config(db)
        today = date.today()

        bets_today = db.query(Bet).filter(
            func.date(Bet.placed_at) == today,
            Bet.status.in_([BetStatus.WON, BetStatus.LOST]),
        ).all()

        wins = sum(1 for b in bets_today if b.status == BetStatus.WON)
        losses = len(bets_today) - wins
        daily_pnl = sum(b.profit_loss or 0 for b in bets_today)

        best_bet = None
        won_bets = [b for b in bets_today if b.status == BetStatus.WON]
        if won_bets:
            best = max(won_bets, key=lambda b: b.profit_loss or 0)
            pred = best.prediction
            if pred:
                m = db.query(Match).filter_by(id=pred.match_id).first()
                if m:
                    best_bet = {
                        "match": f"{m.home_team} vs {m.away_team}",
                        "outcome": pred.outcome,
                        "profit": best.profit_loss or 0,
                    }

        await notifications.notify_daily_summary(
            date_str=today.strftime("%d/%m/%Y"),
            bets_today=len(bets_today),
            wins=wins,
            losses=losses,
            daily_pnl=daily_pnl,
            bankroll=config.current_bankroll_fictif,
            best_bet=best_bet,
            phase=config.current_phase.value,
        )
    except Exception as e:
        logger.error(f"Erreur résumé quotidien : {e}", exc_info=True)
    finally:
        db.close()


async def task_weekly_retrain():
    """Re-entraînement hebdomadaire le dimanche à 23h UTC."""
    logger.info("=== Re-entraînement hebdomadaire démarré ===")
    db = SessionLocal()
    try:
        matches = _get_history_for_features(db, limit=5000)
        if len(matches) < 100:
            logger.warning("Pas assez de données pour le re-entraînement")
            return

        poisson_model.fit(matches)
        xgb_model.fit(matches)
        xgb_model.save()
        xgb_model.model_version = f"v{datetime.utcnow().strftime('%Y%m%d')}"

        await notifications.notify_retrain_complete(
            xgb_model.model_version, len(matches)
        )
        logger.info(f"Re-entraînement terminé : {len(matches)} matchs")
    except Exception as e:
        logger.error(f"Erreur re-entraînement : {e}", exc_info=True)
    finally:
        db.close()


async def task_initial_training():
    """Entraînement initial au premier démarrage."""
    logger.info("=== Entraînement initial sur saison 2024/2025 ===")
    db = SessionLocal()
    try:
        # Vérifier si déjà entraîné
        if poisson_model.is_fitted and xgb_model.is_fitted:
            logger.info("Modèles déjà entraînés, skip")
            return

        # Télécharger les données
        all_data = await scraper.get_all_training_data()
        if len(all_data) < 100:
            logger.warning(f"Données insuffisantes : {len(all_data)} matchs")
            return

        # Parser et sauvegarder en base
        for raw in all_data:
            parsed = scraper.parse_fixture(raw)
            if not db.query(Match).filter_by(api_match_id=parsed.get("api_match_id")).first():
                db.add(Match(**parsed, competition_phase=SystemPhase.PHASE_1))
        db.commit()

        # Entraîner les modèles
        matches = [scraper.parse_fixture(r) for r in all_data]
        finished = [m for m in matches if m.get("status") == "finished"]

        poisson_model.fit(finished)
        xgb_model.fit(finished)
        xgb_model.save()

        # Lancer le backtest
        by_league: dict[str, list] = {}
        for m in finished:
            league = m.get("league", "Unknown")
            by_league.setdefault(league, []).append(m)

        reports = backtest_engine.run_all_leagues(by_league)
        backtest_engine.save_reports(db, reports)

        logger.info(
            f"Entraînement initial terminé : {len(finished)} matchs, "
            f"{len(reports)} ligues backtestées"
        )
    except Exception as e:
        logger.error(f"Erreur entraînement initial : {e}", exc_info=True)
    finally:
        db.close()


def _get_history_for_features(db: Session, limit: int = 3000) -> list[dict]:
    """Récupère l'historique des matchs pour les features."""
    matches = (
        db.query(Match)
        .filter(Match.status == MatchStatus.FINISHED)
        .order_by(desc(Match.match_date))
        .limit(limit)
        .all()
    )
    return [
        {
            "home_team": m.home_team,
            "away_team": m.away_team,
            "league": m.league,
            "match_date": m.match_date.isoformat() if m.match_date else "",
            "status": m.status.value,
            "score_home": m.score_home,
            "score_away": m.score_away,
        }
        for m in matches
    ]


# ── Lifespan ───────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Démarrage du système...")
    create_tables(DATABASE_URL)

    # Charger le modèle XGBoost si disponible
    try:
        xgb_model.load()
        logger.info("Modèle XGBoost chargé depuis disque")
    except FileNotFoundError:
        logger.info("Aucun modèle sauvegardé, entraînement initial requis")

    # Planifier les tâches
    scheduler.add_job(task_daily_analysis, "cron", hour=10, minute=0, id="daily_analysis")
    scheduler.add_job(task_settle_bets, "interval", hours=1, id="settle_bets")
    scheduler.add_job(task_sync_live_scores, "interval", minutes=10, id="sync_scores")
    scheduler.add_job(task_daily_summary, "cron", hour=22, minute=0, id="daily_summary")
    scheduler.add_job(task_weekly_retrain, "cron", day_of_week="sun", hour=23, minute=0, id="retrain")

    scheduler.start()
    logger.info("Scheduler démarré")

    # Entraînement initial en arrière-plan
    scheduler.add_job(task_initial_training, "date", run_date=datetime.utcnow(), id="initial_train")

    yield

    scheduler.shutdown()
    logger.info("Système arrêté")


# ── Application ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="BetBot IA",
    version="1.0.0",
    description="Système de paris sportifs IA — 3 phases",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Servir le frontend React en production
if os.path.exists("frontend/build"):
    app.mount("/static", StaticFiles(directory="frontend/build/static"), name="static")

# ── WebSocket manager ──────────────────────────────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        self.active.remove(ws)

    async def broadcast(self, data: dict):
        for ws in self.active[:]:
            try:
                await ws.send_json(data)
            except Exception:
                self.active.remove(ws)


ws_manager = ConnectionManager()


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


# ── Pydantic schemas ───────────────────────────────────────────────────────────

class Phase3ActivateRequest(BaseModel):
    initial_bankroll_reel: float
    confirmed: bool = False


class BetConfirmRequest(BaseModel):
    bet_id: int
    odd_real: float


class NotifToggleRequest(BaseModel):
    enabled: bool


# ── API Routes ─────────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "time": datetime.utcnow().isoformat(),
        "quota_remaining": scraper.remaining_quota,
    }


@app.get("/api/status")
def get_status(db: Session = Depends(get_db)):
    """Statut complet du système (phase, bankroll, indicateurs)."""
    return phase_mgr.get_current_status(db)


@app.get("/api/dashboard")
def get_dashboard(db: Session = Depends(get_db)):
    """Données complètes pour la page Home du dashboard."""
    config = phase_mgr.get_config(db)

    # Courbe bankroll (30 derniers jours)
    bankroll_history = (
        db.query(BankrollHistory)
        .filter(BankrollHistory.mode == BetMode.FICTIF)
        .order_by(BankrollHistory.date)
        .limit(90)
        .all()
    )

    # Statistiques globales
    all_bets = db.query(Bet).filter(
        Bet.status.in_([BetStatus.WON, BetStatus.LOST])
    ).all()

    total_stake = sum(b.stake for b in all_bets)
    total_profit = sum(b.profit_loss or 0 for b in all_bets)
    wins = sum(1 for b in all_bets if b.status == BetStatus.WON)
    roi = total_profit / total_stake if total_stake > 0 else 0.0
    win_rate = wins / len(all_bets) if all_bets else 0.0

    # Backtest widget
    backtest = db.query(BacktestResult).order_by(desc(BacktestResult.generated_at)).first()

    return {
        "phase": config.current_phase.value,
        "phase_label": phase_mgr.get_current_status(db)["phase_label"],
        "bankroll": config.current_bankroll_fictif,
        "bankroll_initial": config.initial_bankroll_fictif,
        "daily_pnl": sum(
            b.profit_loss or 0 for b in all_bets
            if b.settled_at and b.settled_at.date() == date.today()
        ),
        "roi": roi,
        "win_rate": win_rate,
        "total_bets": len(all_bets),
        "bankroll_curve": [
            {"date": h.date.isoformat(), "balance": h.balance}
            for h in bankroll_history
        ],
        "backtest": {
            "roi": backtest.roi if backtest else None,
            "win_rate": backtest.win_rate if backtest else None,
            "total_bets": backtest.total_bets if backtest else None,
            "league": backtest.league if backtest else None,
        } if backtest else None,
        "max_drawdown": _compute_max_drawdown([h.balance for h in bankroll_history]),
    }


@app.get("/api/bets/today")
def get_today_bets(db: Session = Depends(get_db)):
    """Paris recommandés du jour."""
    config = phase_mgr.get_config(db)
    today = date.today()

    bets = (
        db.query(Bet)
        .filter(func.date(Bet.placed_at) == today)
        .order_by(desc(Bet.placed_at))
        .all()
    )

    result = []
    for bet in bets:
        pred = bet.prediction
        if not pred:
            continue
        m = db.query(Match).filter_by(id=pred.match_id).first()
        if not m:
            continue
        result.append({
            "bet_id": bet.id,
            "match": f"{m.home_team} vs {m.away_team}",
            "home_team": m.home_team,
            "away_team": m.away_team,
            "league": m.league,
            "match_date": m.match_date.isoformat(),
            "market": pred.market,
            "outcome": pred.outcome,
            "prob_ai": pred.prob_ai,
            "edge": pred.edge,
            "odd": bet.odd,
            "stake": bet.stake,
            "status": bet.status.value,
            "profit_loss": bet.profit_loss,
            "mode": bet.mode.value,
            "confirmed": bet.confirmed_by_user,
            "phase": config.current_phase.value,
        })
    return result


@app.get("/api/bets/history")
def get_bets_history(
    limit: int = 50,
    offset: int = 0,
    league: Optional[str] = None,
    market: Optional[str] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Historique paginé des paris avec filtres."""
    query = db.query(Bet)
    if status:
        query = query.filter(Bet.status == status)

    bets = query.order_by(desc(Bet.placed_at)).offset(offset).limit(limit).all()
    result = []
    for bet in bets:
        pred = bet.prediction
        if not pred:
            continue
        if market and pred.market != market:
            continue
        m = db.query(Match).filter_by(id=pred.match_id).first()
        if not m:
            continue
        if league and m.league != league:
            continue
        result.append({
            "bet_id": bet.id,
            "match": f"{m.home_team} vs {m.away_team}",
            "league": m.league,
            "match_date": m.match_date.isoformat() if m.match_date else None,
            "market": pred.market,
            "outcome": pred.outcome,
            "edge": pred.edge,
            "odd": bet.odd,
            "stake": bet.stake,
            "status": bet.status.value,
            "profit_loss": bet.profit_loss,
            "mode": bet.mode.value,
            "phase": bet.phase.value,
            "placed_at": bet.placed_at.isoformat() if bet.placed_at else None,
        })
    return result


@app.get("/api/stats")
def get_stats(db: Session = Depends(get_db)):
    """Statistiques détaillées pour la page Stats."""
    bets = db.query(Bet).filter(
        Bet.status.in_([BetStatus.WON, BetStatus.LOST])
    ).all()

    # ROI par ligue
    roi_by_league: dict[str, dict] = {}
    roi_by_market: dict[str, dict] = {}
    roi_by_phase: dict[str, dict] = {}
    edges = []

    for bet in bets:
        pred = bet.prediction
        if not pred:
            continue
        m = db.query(Match).filter_by(id=pred.match_id).first()
        if not m:
            continue

        pnl = bet.profit_loss or 0
        won = bet.status == BetStatus.WON
        edges.append(pred.edge)

        for key, group_dict in [
            (m.league, roi_by_league),
            (pred.market, roi_by_market),
            (bet.phase.value, roi_by_phase),
        ]:
            if key not in group_dict:
                group_dict[key] = {"stake": 0, "profit": 0, "bets": 0, "wins": 0}
            group_dict[key]["stake"] += bet.stake
            group_dict[key]["profit"] += pnl
            group_dict[key]["bets"] += 1
            group_dict[key]["wins"] += 1 if won else 0

    def compute_roi(d: dict) -> dict:
        for k, v in d.items():
            v["roi"] = v["profit"] / v["stake"] if v["stake"] > 0 else 0
            v["win_rate"] = v["wins"] / v["bets"] if v["bets"] > 0 else 0
        return d

    # Calibration
    calibration = _compute_calibration(bets, db)

    return {
        "roi_by_league": compute_roi(roi_by_league),
        "roi_by_market": compute_roi(roi_by_market),
        "roi_by_phase": compute_roi(roi_by_phase),
        "edge_distribution": edges,
        "calibration": calibration,
        "backtest_results": [
            {
                "league": r.league,
                "season": r.season,
                "roi": r.roi,
                "win_rate": r.win_rate,
                "total_bets": r.total_bets,
                "max_drawdown": r.max_drawdown,
            }
            for r in db.query(BacktestResult).all()
        ],
    }


@app.post("/api/phase3/activate")
def activate_phase3(req: Phase3ActivateRequest, db: Session = Depends(get_db)):
    """Active la Phase 3 (argent réel). Double confirmation requise."""
    result = phase_mgr.activate_phase3(
        db, req.initial_bankroll_reel, confirmed=req.confirmed
    )
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result.get("error"))
    return result


@app.get("/api/phase3/eligibility")
def get_phase3_eligibility(db: Session = Depends(get_db)):
    """Vérifie les critères Phase 3."""
    return phase_mgr.check_phase3_eligibility(db)


@app.post("/api/bets/{bet_id}/confirm")
def confirm_bet(bet_id: int, req: BetConfirmRequest, db: Session = Depends(get_db)):
    """Phase 3 : confirme qu'un pari a été placé avec la cote réelle obtenue."""
    bet = db.query(Bet).filter_by(id=bet_id).first()
    if not bet:
        raise HTTPException(status_code=404, detail="Pari introuvable")
    bet.odd_real = req.odd_real
    bet.confirmed_by_user = True
    db.commit()
    return {"success": True, "bet_id": bet_id, "odd_real": req.odd_real}


@app.get("/api/backtest/run")
async def run_backtest(db: Session = Depends(get_db)):
    """Lance ou relance le backtest sur les données disponibles."""
    history = _get_history_for_features(db, limit=5000)
    if len(history) < 100:
        raise HTTPException(status_code=400, detail="Pas assez de données historiques")

    by_league: dict[str, list] = {}
    for m in history:
        by_league.setdefault(m.get("league", "Unknown"), []).append(m)

    reports = backtest_engine.run_all_leagues(by_league)
    backtest_engine.save_reports(db, reports)

    return {
        "success": True,
        "leagues": len(reports),
        "results": [
            {
                "league": r.league,
                "total_bets": r.total_bets,
                "roi": r.roi,
                "win_rate": r.win_rate,
                "max_drawdown": r.max_drawdown,
            }
            for r in reports
        ],
    }


@app.get("/api/notifications/test")
async def test_notification():
    """Envoie une notification Telegram de test."""
    sent = await notifications._send(
        "🤖 <b>BetBot IA — Test</b>\nLes notifications Telegram fonctionnent !"
    )
    return {"sent": sent}


# ── Helpers ────────────────────────────────────────────────────────────────────

def _compute_max_drawdown(curve: list[float]) -> float:
    if not curve:
        return 0.0
    peak = curve[0]
    max_dd = 0.0
    for val in curve:
        if val > peak:
            peak = val
        dd = (peak - val) / peak if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
    return max_dd


def _compute_calibration(bets: list[Bet], db: Session) -> list[dict]:
    """Calibration : prob estimée vs win rate réel par bucket."""
    buckets: dict[float, dict] = {round(i * 0.1 + 0.05, 2): {"p": [], "w": []} for i in range(10)}
    for bet in bets:
        pred = bet.prediction
        if not pred:
            continue
        bucket = round(min(int(pred.prob_ai * 10) * 0.1 + 0.05, 0.95), 2)
        if bucket in buckets:
            buckets[bucket]["p"].append(pred.prob_ai)
            buckets[bucket]["w"].append(1 if bet.status == BetStatus.WON else 0)

    import numpy as np
    result = []
    for k, v in buckets.items():
        if v["p"]:
            result.append({
                "bucket": k,
                "predicted": float(np.mean(v["p"])),
                "actual": float(np.mean(v["w"])),
                "n": len(v["p"]),
            })
    return result


# ── Serve React SPA ────────────────────────────────────────────────────────────

from fastapi.responses import FileResponse

@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    """Sert le frontend React pour toutes les routes non-API."""
    build_dir = "frontend/build"
    if os.path.exists(build_dir):
        return FileResponse(f"{build_dir}/index.html")
    return {"message": "Frontend non compilé. Lance npm run build dans /frontend."}
