"""
Gestionnaire des 3 phases du système.
Surveille les conditions de bascule et orchestre les transitions automatiques.
"""
from datetime import datetime, timedelta
from typing import Optional

from loguru import logger
from sqlalchemy.orm import Session

from backend.database.models import (
    BankrollHistory, BetMode, Bet, BetStatus, PhaseConfig, SystemPhase
)
from backend.services.scraper import MAJOR_LEAGUES, APIFootballScraper


class PhaseManager:
    """
    Gère la machine à états des 3 phases :

    PHASE_1 → PHASE_2 : détection automatique des championnats majeurs (août/sept)
    PHASE_2 → PHASE_3 : validation manuelle après 14j de simulation + critères ROI
    """

    # Durée de la simulation Phase 2 (jours)
    PHASE_2_DURATION_DAYS = 14

    # Critères pour proposer Phase 3
    PHASE_3_MIN_ROI = 0.10
    PHASE_3_MIN_WIN_RATE = 0.55
    PHASE_3_MAX_DRAWDOWN = 0.15

    def __init__(self, scraper: Optional[APIFootballScraper] = None):
        self.scraper = scraper

    def get_config(self, db: Session) -> PhaseConfig:
        """Récupère (ou crée) la configuration système."""
        config = db.query(PhaseConfig).first()
        if not config:
            config = PhaseConfig(
                current_phase=SystemPhase.PHASE_1,
                initial_bankroll_fictif=10_000.0,
                current_bankroll_fictif=10_000.0,
            )
            db.add(config)
            db.commit()
            db.refresh(config)
        return config

    async def check_phase_transition(self, db: Session) -> Optional[str]:
        """
        Vérifie si une transition de phase est requise.
        Retourne le nom de la nouvelle phase si transition, None sinon.
        """
        config = self.get_config(db)

        if config.current_phase == SystemPhase.PHASE_1:
            return await self._check_phase1_to_2(db, config)
        elif config.current_phase == SystemPhase.PHASE_2:
            return self._check_phase2_end(db, config)

        return None

    async def _check_phase1_to_2(self, db: Session, config: PhaseConfig) -> Optional[str]:
        """
        Phase 1 → Phase 2 : détecte les premiers matchs des championnats majeurs.
        Basculement automatique quand au moins 1 ligue majeure a des matchs programmés.
        """
        if not self.scraper:
            return None

        try:
            has_major = await self._detect_major_leagues()
        except Exception as e:
            logger.warning(f"Vérification ligues majeures échouée : {e}")
            return None

        if has_major:
            logger.info("Championnats majeurs détectés — bascule vers Phase 2")
            self._transition_to_phase2(db, config)
            return "phase_2"

        return None

    async def _detect_major_leagues(self) -> bool:
        """Vérifie si au moins 2 ligues majeures ont des matchs dans les 7 prochains jours."""
        from datetime import date
        today = date.today().isoformat()
        in_7_days = (date.today() + timedelta(days=7)).isoformat()

        leagues_with_matches = 0
        for name, league_id in list(MAJOR_LEAGUES.items())[:3]:  # Max 3 requêtes
            fixtures = await self.scraper.get_fixtures(
                league_id, 2025, from_date=today, to_date=in_7_days
            )
            if fixtures:
                leagues_with_matches += 1
                logger.info(f"Ligue majeure active : {name} ({len(fixtures)} matchs)")

            if leagues_with_matches >= 2:
                return True

        return False

    def _transition_to_phase2(self, db: Session, config: PhaseConfig) -> None:
        """Effectue la transition vers Phase 2."""
        now = datetime.utcnow()
        config.current_phase = SystemPhase.PHASE_2
        config.phase_2_start_date = now
        config.phase_2_end_date = now + timedelta(days=self.PHASE_2_DURATION_DAYS)
        db.commit()
        logger.info(
            f"PHASE 2 activée. "
            f"Fin prévue : {config.phase_2_end_date.strftime('%Y-%m-%d')}"
        )

    def _check_phase2_end(self, db: Session, config: PhaseConfig) -> Optional[str]:
        """
        Phase 2 : vérifie si les 14 jours de simulation sont écoulés.
        Calcule les stats et notifie si critères Phase 3 atteints.
        """
        if config.phase_2_end_date and datetime.utcnow() >= config.phase_2_end_date:
            stats = self._compute_phase2_stats(db)
            config.phase2_roi = stats.get("roi")
            config.phase2_win_rate = stats.get("win_rate")
            config.phase2_max_drawdown = stats.get("max_drawdown")
            db.commit()
            logger.info(
                f"Phase 2 terminée. "
                f"ROI={stats.get('roi', 0):.1%} | "
                f"Win={stats.get('win_rate', 0):.1%} | "
                f"DD={stats.get('max_drawdown', 0):.1%}"
            )
            return "phase_2_ended"
        return None

    def _compute_phase2_stats(self, db: Session) -> dict:
        """Calcule les statistiques de la Phase 2."""
        bets = (
            db.query(Bet)
            .filter(
                Bet.phase == SystemPhase.PHASE_2,
                Bet.status.in_([BetStatus.WON, BetStatus.LOST]),
            )
            .all()
        )

        if not bets:
            return {"roi": 0.0, "win_rate": 0.0, "max_drawdown": 0.0}

        total_stake = sum(b.stake for b in bets)
        total_profit = sum(b.profit_loss or 0 for b in bets)
        wins = sum(1 for b in bets if b.status == BetStatus.WON)
        roi = total_profit / total_stake if total_stake > 0 else 0.0
        win_rate = wins / len(bets)

        # Reconstituer la courbe bankroll Phase 2
        bankroll = 10_000.0
        curve = [bankroll]
        for b in sorted(bets, key=lambda x: x.settled_at or datetime.min):
            bankroll += b.profit_loss or 0
            curve.append(bankroll)

        max_dd = self._compute_max_drawdown(curve)

        return {
            "roi": roi,
            "win_rate": win_rate,
            "max_drawdown": max_dd,
            "total_bets": len(bets),
            "wins": wins,
        }

    def _compute_max_drawdown(self, curve: list[float]) -> float:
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

    def check_phase3_eligibility(self, db: Session) -> dict:
        """Vérifie si les critères Phase 3 sont remplis (pour affichage dashboard)."""
        config = self.get_config(db)

        roi = config.phase2_roi or 0.0
        win_rate = config.phase2_win_rate or 0.0
        max_dd = config.phase2_max_drawdown or 1.0

        roi_ok = roi >= self.PHASE_3_MIN_ROI
        win_ok = win_rate >= self.PHASE_3_MIN_WIN_RATE
        dd_ok = max_dd <= self.PHASE_3_MAX_DRAWDOWN
        eligible = roi_ok and win_ok and dd_ok

        return {
            "eligible": eligible,
            "roi": roi,
            "roi_ok": roi_ok,
            "roi_threshold": self.PHASE_3_MIN_ROI,
            "win_rate": win_rate,
            "win_ok": win_ok,
            "win_threshold": self.PHASE_3_MIN_WIN_RATE,
            "max_drawdown": max_dd,
            "dd_ok": dd_ok,
            "dd_threshold": self.PHASE_3_MAX_DRAWDOWN,
        }

    def activate_phase3(
        self,
        db: Session,
        initial_bankroll_reel: float,
        confirmed: bool = False,
    ) -> dict:
        """
        Active Phase 3 (argent réel). Nécessite double confirmation.
        Doit être appelé avec confirmed=True uniquement après validation UI.
        """
        if not confirmed:
            return {"success": False, "error": "Double confirmation requise"}

        eligibility = self.check_phase3_eligibility(db)
        if not eligibility["eligible"]:
            return {
                "success": False,
                "error": "Critères Phase 3 non atteints",
                "details": eligibility,
            }

        config = self.get_config(db)
        config.current_phase = SystemPhase.PHASE_3
        config.phase_3_activated = True
        config.phase_3_activation_date = datetime.utcnow()
        config.initial_bankroll_reel = initial_bankroll_reel
        config.current_bankroll_reel = initial_bankroll_reel
        db.commit()

        logger.info(
            f"PHASE 3 ACTIVÉE — Bankroll réelle : {initial_bankroll_reel:.0f} CFA"
        )
        return {"success": True, "phase": "phase_3", "bankroll": initial_bankroll_reel}

    def update_bankroll(
        self,
        db: Session,
        profit_loss: float,
        mode: BetMode = BetMode.FICTIF,
    ) -> float:
        """Met à jour la bankroll et enregistre dans l'historique."""
        config = self.get_config(db)

        if mode == BetMode.FICTIF:
            config.current_bankroll_fictif += profit_loss
            new_balance = config.current_bankroll_fictif
        else:
            if config.current_bankroll_reel is None:
                raise ValueError("Bankroll réelle non initialisée")
            config.current_bankroll_reel += profit_loss
            new_balance = config.current_bankroll_reel

        db.add(BankrollHistory(
            date=datetime.utcnow(),
            balance=new_balance,
            daily_pnl=profit_loss,
            mode=mode,
            phase=config.current_phase,
        ))
        db.commit()
        return new_balance

    def get_current_status(self, db: Session) -> dict:
        """Retourne le statut complet du système pour le dashboard."""
        config = self.get_config(db)

        phase_labels = {
            SystemPhase.PHASE_1: "Mode Phase 1 — Compétitions de transition",
            SystemPhase.PHASE_2: "Mode Phase 2 — Championnats majeurs — Simulation",
            SystemPhase.PHASE_3: "Mode Phase 3 — Argent réel",
        }

        return {
            "phase": config.current_phase.value,
            "phase_label": phase_labels.get(config.current_phase, ""),
            "bankroll_fictif": config.current_bankroll_fictif,
            "bankroll_reel": config.current_bankroll_reel,
            "phase_2_start": config.phase_2_start_date.isoformat() if config.phase_2_start_date else None,
            "phase_2_end": config.phase_2_end_date.isoformat() if config.phase_2_end_date else None,
            "phase_3_activated": config.phase_3_activated,
            "phase2_roi": config.phase2_roi,
            "phase2_win_rate": config.phase2_win_rate,
            "phase2_max_drawdown": config.phase2_max_drawdown,
        }
