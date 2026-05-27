"""
Moteur de sélection des paris : fusionne Poisson + XGBoost, calcule l'edge,
applique les filtres qualité, et sélectionne les 6 meilleurs paris du jour.
"""
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from loguru import logger
from sqlalchemy.orm import Session

from backend.database.models import (
    Bet, BetMode, BetStatus, Match, Odds, PhaseConfig, Prediction, SystemPhase
)
from backend.models.kelly import KellyCalculator, StakeResult
from backend.models.poisson import DixonColesPoisson
from backend.models.xgboost_model import XGBoostPredictor
from backend.services.notifications import NotificationService


@dataclass
class BetCandidate:
    """Candidat pari avant validation finale."""
    match_id: int
    home_team: str
    away_team: str
    league: str
    match_date: datetime
    market: str        # 1x2, over_under_2_5, btts
    outcome: str       # home, draw, away, over, under, yes, no
    prob_ai: float
    prob_implied: float
    edge: float
    odd: float
    lambda_home: Optional[float] = None
    lambda_away: Optional[float] = None
    xgb_confidence: Optional[float] = None
    stake_result: Optional[StakeResult] = None
    model_version: str = "v1.0"


class BetEngine:
    """
    Pipeline de décision :
    1. Pour chaque match du jour avec cotes disponibles
    2. Calcul des probabilités Poisson + XGBoost
    3. Moyenne pondérée des deux modèles
    4. Calcul edge vs cotes bookmaker
    5. Filtre : edge ≥ 7% (simples), edge ≥ 10% (combinés)
    6. Tri par edge décroissant, sélection top 6
    7. Optionnel : construction d'un combiné 2 sélections si éligible
    """

    # Poids de fusion des modèles (total = 1.0)
    POISSON_WEIGHT = 0.45
    XGB_WEIGHT = 0.55

    EDGE_THRESHOLD_SIMPLE = 0.07
    EDGE_THRESHOLD_COMBINED = 0.10
    MAX_BETS_PER_DAY = 6

    def __init__(
        self,
        poisson: DixonColesPoisson,
        xgboost: XGBoostPredictor,
        kelly: KellyCalculator,
        notifications: Optional[NotificationService] = None,
    ):
        self.poisson = poisson
        self.xgboost = xgboost
        self.kelly = kelly
        self.notifications = notifications

    def _blend_probs(self, p_poisson: float, p_xgb: float) -> float:
        """Moyenne pondérée Poisson/XGBoost."""
        return self.POISSON_WEIGHT * p_poisson + self.XGB_WEIGHT * p_xgb

    def _compute_edge(self, prob_ai: float, odd: float) -> float:
        """Edge = (p_IA - p_implicite) / p_implicite."""
        if odd <= 1.0:
            return 0.0
        prob_implied = 1.0 / odd
        return (prob_ai - prob_implied) / prob_implied

    def analyze_match(
        self,
        match: Match,
        odds_list: list[Odds],
        history: list[dict],
        standings: Optional[dict] = None,
    ) -> list[BetCandidate]:
        """
        Analyse un match et retourne la liste des candidats par marché.
        """
        if not odds_list:
            return []

        candidates = []

        # --- Calcul probabilités ---
        try:
            poisson_probs = self.poisson.predict(match.home_team, match.away_team)
        except Exception as e:
            logger.warning(f"Poisson échec pour {match.home_team} vs {match.away_team}: {e}")
            return []

        try:
            xgb_pred = self.xgboost.predict(
                match.home_team,
                match.away_team,
                match.match_date.isoformat(),
                history,
                standings,
            )
        except Exception as e:
            logger.warning(f"XGBoost échec pour {match.home_team} vs {match.away_team}: {e}")
            xgb_pred = None

        # --- Probabilités fusionnées par outcome ---
        prob_map = {
            ("1x2", "home"): self._blend_probs(
                poisson_probs.prob_home_win,
                xgb_pred.prob_home if xgb_pred else poisson_probs.prob_home_win,
            ),
            ("1x2", "draw"): self._blend_probs(
                poisson_probs.prob_draw,
                xgb_pred.prob_draw if xgb_pred else poisson_probs.prob_draw,
            ),
            ("1x2", "away"): self._blend_probs(
                poisson_probs.prob_away_win,
                xgb_pred.prob_away if xgb_pred else poisson_probs.prob_away_win,
            ),
            ("over_under_2_5", "over"): self._blend_probs(
                poisson_probs.prob_over_2_5,
                xgb_pred.prob_over_2_5 if xgb_pred else poisson_probs.prob_over_2_5,
            ),
            ("over_under_2_5", "under"): self._blend_probs(
                poisson_probs.prob_under_2_5,
                xgb_pred.prob_under_2_5 if xgb_pred else poisson_probs.prob_under_2_5,
            ),
            ("btts", "yes"): self._blend_probs(
                poisson_probs.prob_btts_yes,
                xgb_pred.prob_btts_yes if xgb_pred else poisson_probs.prob_btts_yes,
            ),
            ("btts", "no"): self._blend_probs(
                poisson_probs.prob_btts_no,
                xgb_pred.prob_btts_no if xgb_pred else poisson_probs.prob_btts_no,
            ),
        }

        # Grouper les cotes par (market, outcome)
        odds_map: dict[tuple, float] = {}
        for o in odds_list:
            key = (o.market, o.outcome)
            if key not in odds_map or o.odd_value < odds_map[key]:
                odds_map[key] = o.odd_value  # Meilleure cote disponible

        # --- Construire les candidats ---
        for (market, outcome), prob_ai in prob_map.items():
            odd = odds_map.get((market, outcome))
            if odd is None or odd <= 1.01:
                continue

            prob_implied = 1.0 / odd
            edge = self._compute_edge(prob_ai, odd)

            candidates.append(BetCandidate(
                match_id=match.id,
                home_team=match.home_team,
                away_team=match.away_team,
                league=match.league,
                match_date=match.match_date,
                market=market,
                outcome=outcome,
                prob_ai=prob_ai,
                prob_implied=prob_implied,
                edge=edge,
                odd=odd,
                lambda_home=poisson_probs.lambda_home,
                lambda_away=poisson_probs.lambda_away,
                xgb_confidence=xgb_pred.confidence if xgb_pred else None,
            ))

        return candidates

    def select_bets(
        self,
        candidates: list[BetCandidate],
        bankroll: float,
        bets_placed_today: int = 0,
    ) -> list[BetCandidate]:
        """
        Filtre et sélectionne les meilleurs paris.
        Maximum MAX_BETS_PER_DAY - bets_placed_today paris.
        """
        slots = self.MAX_BETS_PER_DAY - bets_placed_today
        if slots <= 0:
            logger.info("Maximum de paris quotidiens atteint")
            return []

        # Filtre edge minimum
        filtered = [
            c for c in candidates
            if c.edge >= self.EDGE_THRESHOLD_SIMPLE
        ]

        # Filtre : pas de doublon sur le même match (garder meilleur edge)
        seen_matches: dict[tuple, BetCandidate] = {}
        for c in filtered:
            key = (c.match_id, c.market)
            if key not in seen_matches or c.edge > seen_matches[key].edge:
                seen_matches[key] = c

        # Tri par edge décroissant
        ranked = sorted(seen_matches.values(), key=lambda x: x.edge, reverse=True)
        selected = ranked[:slots]

        # Calcul des mises Kelly
        for c in selected:
            c.stake_result = self.kelly.calculate(bankroll, c.prob_ai, c.odd)

        logger.info(
            f"Sélection : {len(selected)}/{len(candidates)} candidats "
            f"(edge ≥ {self.EDGE_THRESHOLD_SIMPLE:.0%})"
        )
        return selected

    def build_combined(
        self,
        candidates: list[BetCandidate],
        bankroll: float,
    ) -> Optional[tuple[BetCandidate, BetCandidate]]:
        """
        Construit un combiné 2 sélections si conditions réunies :
        - Edge ≥ 10% sur chaque sélection
        - Ligues différentes
        """
        eligible = [
            c for c in candidates
            if c.edge >= self.EDGE_THRESHOLD_COMBINED
        ]

        # Trouver la meilleure paire inter-ligues
        best_pair = None
        best_combined_edge = 0.0

        for i, c1 in enumerate(eligible):
            for c2 in eligible[i + 1:]:
                if c1.league == c2.league:
                    continue
                if c1.match_id == c2.match_id:
                    continue
                combined_edge = (c1.edge + c2.edge) / 2
                if combined_edge > best_combined_edge:
                    best_combined_edge = combined_edge
                    best_pair = (c1, c2)

        if best_pair:
            logger.info(
                f"Combiné : {best_pair[0].home_team} vs {best_pair[0].away_team} "
                f"+ {best_pair[1].home_team} vs {best_pair[1].away_team} "
                f"(edge moyen : {best_combined_edge:.1%})"
            )
        return best_pair

    def save_bets(
        self,
        db: Session,
        selected: list[BetCandidate],
        phase_config: PhaseConfig,
        model_version: str = "v1.0",
    ) -> list[Bet]:
        """Persiste les prédictions et paris en base."""
        saved_bets = []

        for c in selected:
            # Prédiction
            pred = Prediction(
                match_id=c.match_id,
                model_version=model_version,
                outcome=c.outcome,
                market=c.market,
                prob_ai=c.prob_ai,
                prob_implied=c.prob_implied,
                edge=c.edge,
                lambda_home=c.lambda_home,
                lambda_away=c.lambda_away,
                xgb_confidence=c.xgb_confidence,
            )
            db.add(pred)
            db.flush()

            # Pari
            stake = c.stake_result.stake if c.stake_result else phase_config.current_bankroll_fictif * 0.02
            mode = BetMode.REEL if phase_config.current_phase == SystemPhase.PHASE_3 else BetMode.FICTIF

            bet = Bet(
                prediction_id=pred.id,
                bet_type="simple",
                stake=stake,
                odd=c.odd,
                expected_value=self.kelly.expected_value(c.prob_ai, c.odd),
                status=BetStatus.PENDING,
                mode=mode,
                phase=phase_config.current_phase,
            )
            db.add(bet)
            db.flush()
            saved_bets.append(bet)

            logger.info(
                f"[BET SAVED] {c.home_team} vs {c.away_team} | "
                f"{c.market}/{c.outcome} | edge={c.edge:.1%} | "
                f"cote={c.odd:.2f} | mise={stake:.0f} CFA"
            )

        db.commit()
        return saved_bets

    def settle_bets(self, db: Session, match: Match) -> list[Bet]:
        """
        Règle les paris d'un match terminé.
        Met à jour profit/perte et bankroll.
        """
        if match.status != "finished" or match.score_home is None:
            return []

        settled = []
        gh, ga = match.score_home, match.score_away

        # Récupérer tous les paris pending pour ce match
        bets = (
            db.query(Bet)
            .join(Prediction)
            .filter(
                Prediction.match_id == match.id,
                Bet.status == BetStatus.PENDING,
            )
            .all()
        )

        for bet in bets:
            pred = bet.prediction
            outcome = pred.outcome
            market = pred.market
            won = self._check_result(outcome, market, gh, ga)

            # Utiliser la cote réelle en Phase 3 si disponible
            effective_odd = bet.odd_real if bet.odd_real else bet.odd

            if won:
                bet.profit_loss = bet.stake * (effective_odd - 1)
                bet.status = BetStatus.WON
            else:
                bet.profit_loss = -bet.stake
                bet.status = BetStatus.LOST

            bet.settled_at = datetime.utcnow()
            settled.append(bet)

            logger.info(
                f"[SETTLED] {market}/{outcome} | "
                f"{'WON' if won else 'LOST'} | "
                f"P&L={bet.profit_loss:+.0f} CFA"
            )

        db.commit()
        return settled

    def _check_result(self, outcome: str, market: str, gh: int, ga: int) -> bool:
        """Vérifie si un résultat correspond à l'outcome parié."""
        if market == "1x2":
            if outcome == "home":
                return gh > ga
            elif outcome == "draw":
                return gh == ga
            elif outcome == "away":
                return ga > gh
        elif market == "over_under_2_5":
            total = gh + ga
            if outcome == "over":
                return total > 2
            elif outcome == "under":
                return total <= 2
        elif market == "btts":
            btts = gh > 0 and ga > 0
            if outcome == "yes":
                return btts
            elif outcome == "no":
                return not btts
        return False
