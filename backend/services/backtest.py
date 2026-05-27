"""
Backtesting de la saison 2024/2025 : simule tous les paris que le modèle aurait faits,
calcule ROI, max drawdown, win rate, calibration par ligue.
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import numpy as np
from loguru import logger
from sqlalchemy.orm import Session

from backend.database.models import BacktestResult, SystemPhase
from backend.models.kelly import KellyCalculator
from backend.models.poisson import DixonColesPoisson
from backend.models.xgboost_model import XGBoostPredictor
from backend.services.bet_engine import BetEngine, BetCandidate


@dataclass
class BacktestBet:
    """Un pari du backtest."""
    match_date: str
    home_team: str
    away_team: str
    league: str
    market: str
    outcome: str
    prob_ai: float
    odd: float
    edge: float
    stake: float
    won: bool
    profit_loss: float
    bankroll_after: float


@dataclass
class BacktestReport:
    """Rapport de backtesting complet."""
    league: str
    season: str
    total_bets: int = 0
    wins: int = 0
    losses: int = 0
    voids: int = 0
    roi: float = 0.0
    total_stake: float = 0.0
    total_profit: float = 0.0
    max_drawdown: float = 0.0
    win_rate: float = 0.0
    avg_edge: float = 0.0
    avg_odd: float = 0.0
    bets: list[BacktestBet] = field(default_factory=list)
    bankroll_curve: list[float] = field(default_factory=list)
    # Calibration : prob buckets vs win rate réel
    calibration: dict = field(default_factory=dict)


class BacktestEngine:
    """
    Backtest walk-forward : utilise les données jusqu'à J-1 pour prédire J.
    Évite le look-ahead bias en n'utilisant que les matchs passés comme features.
    """

    INITIAL_BANKROLL = 10_000.0  # CFA
    EDGE_THRESHOLD = 0.07
    MAX_BETS_PER_DAY = 6

    def __init__(
        self,
        poisson: DixonColesPoisson,
        xgboost: XGBoostPredictor,
        kelly: KellyCalculator,
    ):
        self.poisson = poisson
        self.xgboost = xgboost
        self.kelly = kelly
        self.engine = BetEngine(poisson, xgboost, kelly)

    def _check_result(self, outcome: str, market: str, gh: int, ga: int) -> Optional[bool]:
        """None = void (données manquantes)."""
        if gh is None or ga is None:
            return None

        if market == "1x2":
            if outcome == "home":
                return gh > ga
            elif outcome == "draw":
                return gh == ga
            elif outcome == "away":
                return ga > gh
        elif market == "over_under_2_5":
            if outcome == "over":
                return gh + ga > 2
            elif outcome == "under":
                return gh + ga <= 2
        elif market == "btts":
            btts = gh > 0 and ga > 0
            return btts if outcome == "yes" else not btts
        return None

    def _compute_max_drawdown(self, curve: list[float]) -> float:
        """Max drawdown en pourcentage depuis le pic."""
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

    def _compute_calibration(self, bets: list[BacktestBet]) -> dict:
        """
        Calibration : divise les paris en buckets de probabilité (0.1, 0.2, ... 0.9)
        et compare la prob estimée avec le win rate réel dans chaque bucket.
        """
        buckets = {
            round(b * 0.1 + 0.05, 2): {"predicted": [], "actual": []}
            for b in range(10)
        }

        for bet in bets:
            bucket_key = round(min(int(bet.prob_ai * 10) * 0.1 + 0.05, 0.95), 2)
            if bucket_key in buckets:
                buckets[bucket_key]["predicted"].append(bet.prob_ai)
                buckets[bucket_key]["actual"].append(1 if bet.won else 0)

        result = {}
        for key, data in buckets.items():
            if data["predicted"]:
                result[str(key)] = {
                    "avg_predicted": float(np.mean(data["predicted"])),
                    "actual_win_rate": float(np.mean(data["actual"])),
                    "n": len(data["predicted"]),
                }
        return result

    def run_league(
        self,
        matches: list[dict],
        league: str,
        season: str = "2024/2025",
        odds_data: Optional[dict] = None,
    ) -> BacktestReport:
        """
        Backtest walk-forward sur une ligue.
        matches : liste triée par date (les plus anciens en premier).
        odds_data : dict {api_match_id: {(market, outcome): odd}} — si None, utilise cotes implicites.
        """
        report = BacktestReport(league=league, season=season)
        bankroll = self.INITIAL_BANKROLL
        report.bankroll_curve.append(bankroll)

        # Trier par date
        sorted_matches = sorted(
            [m for m in matches if m.get("status") == "finished"],
            key=lambda x: x.get("match_date", ""),
        )

        if len(sorted_matches) < 30:
            logger.warning(f"Backtest {league} : seulement {len(sorted_matches)} matchs, skip")
            return report

        logger.info(f"Backtest {league} : {len(sorted_matches)} matchs")

        # Entraîner le modèle sur les 60 premiers matchs minimum
        min_train = max(60, len(sorted_matches) // 4)

        for i, match in enumerate(sorted_matches[min_train:], start=min_train):
            # Walk-forward : utilise uniquement les matchs précédents comme history
            train_data = sorted_matches[:i]

            # Re-entraîner Poisson (léger, rapide)
            try:
                self.poisson.fit(train_data)
            except Exception:
                continue

            # Re-entraîner XGBoost si assez de données (coûteux → tous les 50 matchs)
            if i % 50 == 0 and len(train_data) >= 100:
                try:
                    self.xgboost.fit(train_data, history=train_data)
                except Exception as e:
                    logger.debug(f"XGBoost skip à i={i}: {e}")

            # Prédire pour le match courant
            gh = match.get("score_home")
            ga = match.get("score_away")
            if gh is None or ga is None:
                continue

            match_id = match.get("api_match_id", i)
            match_odds = {}
            if odds_data:
                match_odds = odds_data.get(match_id, {})

            # Construire les candidats
            bets_today = 0
            for market, outcome, prob_ai in self._get_predictions(match):
                if bets_today >= self.MAX_BETS_PER_DAY:
                    break

                # Cote : depuis odds_data ou implicite (prob → cote sans marge)
                odd = match_odds.get((market, outcome))
                if odd is None:
                    # Proxy : cote implicite de la prob IA avec marge 5%
                    if prob_ai > 0:
                        odd = round((1 / prob_ai) * 1.05, 2)
                    else:
                        continue

                edge = self.engine._compute_edge(prob_ai, odd)
                if edge < self.EDGE_THRESHOLD:
                    continue

                # Calcul mise
                stake_result = self.kelly.calculate(bankroll, prob_ai, odd)
                stake = stake_result.stake

                won = self._check_result(outcome, market, gh, ga)
                if won is None:
                    continue

                profit_loss = stake * (odd - 1) if won else -stake
                bankroll += profit_loss

                report.bets.append(BacktestBet(
                    match_date=match.get("match_date", ""),
                    home_team=match.get("home_team", ""),
                    away_team=match.get("away_team", ""),
                    league=league,
                    market=market,
                    outcome=outcome,
                    prob_ai=prob_ai,
                    odd=odd,
                    edge=edge,
                    stake=stake,
                    won=won,
                    profit_loss=profit_loss,
                    bankroll_after=bankroll,
                ))
                report.bankroll_curve.append(bankroll)
                bets_today += 1

                if won:
                    report.wins += 1
                else:
                    report.losses += 1
                report.total_bets += 1
                report.total_stake += stake
                report.total_profit += profit_loss

        # Calcul des métriques finales
        if report.total_bets > 0:
            report.win_rate = report.wins / report.total_bets
            report.roi = report.total_profit / report.total_stake if report.total_stake > 0 else 0.0
            report.avg_edge = float(np.mean([b.edge for b in report.bets]))
            report.avg_odd = float(np.mean([b.odd for b in report.bets]))
            report.max_drawdown = self._compute_max_drawdown(report.bankroll_curve)
            report.calibration = self._compute_calibration(report.bets)

        logger.info(
            f"Backtest {league} terminé : "
            f"{report.total_bets} paris | ROI={report.roi:.1%} | "
            f"Win={report.win_rate:.1%} | MaxDD={report.max_drawdown:.1%}"
        )
        return report

    def _get_predictions(self, match: dict) -> list[tuple[str, str, float]]:
        """Retourne les (market, outcome, prob_ai) pour un match."""
        predictions = []
        try:
            p = self.poisson.predict(match["home_team"], match["away_team"])
            predictions.extend([
                ("1x2", "home", p.prob_home_win),
                ("1x2", "draw", p.prob_draw),
                ("1x2", "away", p.prob_away_win),
                ("over_under_2_5", "over", p.prob_over_2_5),
                ("over_under_2_5", "under", p.prob_under_2_5),
                ("btts", "yes", p.prob_btts_yes),
                ("btts", "no", p.prob_btts_no),
            ])
        except Exception:
            pass
        return predictions

    def run_all_leagues(
        self,
        matches_by_league: dict[str, list[dict]],
        season: str = "2024/2025",
    ) -> list[BacktestReport]:
        """Backtest sur toutes les ligues majeures."""
        reports = []
        for league, matches in matches_by_league.items():
            try:
                # Entraînement initial sur la première moitié des données
                half = len(matches) // 2
                if half >= 30:
                    self.poisson.fit(matches[:half])
                report = self.run_league(matches, league, season)
                reports.append(report)
            except Exception as e:
                logger.error(f"Backtest {league} échoué : {e}")
        return reports

    def save_reports(self, db: Session, reports: list[BacktestReport]) -> None:
        """Sauvegarde les rapports en base (upsert par season+league)."""
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        for r in reports:
            existing = (
                db.query(BacktestResult)
                .filter_by(season=r.season, league=r.league)
                .first()
            )
            if existing:
                existing.total_bets = r.total_bets
                existing.wins = r.wins
                existing.losses = r.losses
                existing.roi = r.roi
                existing.total_stake = r.total_stake
                existing.total_profit = r.total_profit
                existing.max_drawdown = r.max_drawdown
                existing.win_rate = r.win_rate
                existing.avg_edge = r.avg_edge
                existing.avg_odd = r.avg_odd
                existing.generated_at = datetime.utcnow()
            else:
                db.add(BacktestResult(
                    season=r.season,
                    league=r.league,
                    total_bets=r.total_bets,
                    wins=r.wins,
                    losses=r.losses,
                    roi=r.roi,
                    total_stake=r.total_stake,
                    total_profit=r.total_profit,
                    max_drawdown=r.max_drawdown,
                    win_rate=r.win_rate,
                    avg_edge=r.avg_edge,
                    avg_odd=r.avg_odd,
                ))
        db.commit()
        logger.info(f"Rapports backtest sauvegardés : {len(reports)} ligues")

    def check_phase3_criteria(self, reports: list[BacktestReport]) -> dict:
        """
        Vérifie si les critères de déclenchement Phase 3 sont atteints.
        ROI ≥ 10%, Win rate ≥ 55%, Max drawdown ≤ 15%.
        """
        if not reports:
            return {"eligible": False, "reason": "Aucun rapport disponible"}

        avg_roi = float(np.mean([r.roi for r in reports]))
        avg_win_rate = float(np.mean([r.win_rate for r in reports]))
        max_dd = float(max([r.max_drawdown for r in reports]))

        roi_ok = avg_roi >= 0.10
        win_ok = avg_win_rate >= 0.55
        dd_ok = max_dd <= 0.15

        return {
            "eligible": roi_ok and win_ok and dd_ok,
            "roi": avg_roi,
            "win_rate": avg_win_rate,
            "max_drawdown": max_dd,
            "roi_ok": roi_ok,
            "win_ok": win_ok,
            "dd_ok": dd_ok,
        }
