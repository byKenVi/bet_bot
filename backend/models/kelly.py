"""
Calcul de la mise hybride : base 2% bankroll + ajustement Kelly partiel 50%.
Formule : mise = (bankroll × 0.02) × (1 + kelly_50 / base_stake), plafonnée à 4%.
"""
from dataclasses import dataclass
from typing import Optional

from loguru import logger


@dataclass
class StakeResult:
    """Résultat du calcul de mise."""
    stake: float          # Mise absolue en CFA
    stake_pct: float      # Pourcentage de la bankroll
    kelly_full: float     # Kelly complet (informatif)
    kelly_half: float     # Kelly 50% utilisé
    base_stake: float     # Mise de base (2% bankroll)
    edge: float
    odd: float
    bankroll: float


class KellyCalculator:
    """
    Stratégie hybride Kelly.

    Paramètres :
        base_pct      : Mise de base = 2% de la bankroll
        kelly_fraction: Fraction Kelly utilisée (0.5 = half-Kelly)
        min_pct       : Mise minimum = 1% (edge faible)
        max_pct       : Mise maximum = 4% (edge fort)
        max_daily_bets: Maximum 6 paris par jour
    """

    BASE_PCT = 0.02
    KELLY_FRACTION = 0.50
    MIN_PCT = 0.01
    MAX_PCT = 0.04
    MAX_DAILY_BETS = 6
    COMBINED_STAKE_PCT = 0.01  # Mise fixe 1% pour les combinés

    def kelly_full(self, prob: float, odd: float) -> float:
        """
        Formule Kelly complète.
        f* = (p × (b+1) - 1) / b   avec b = odd - 1
        """
        b = odd - 1
        if b <= 0:
            return 0.0
        f = (prob * (b + 1) - 1) / b
        return max(f, 0.0)

    def kelly_half(self, prob: float, odd: float) -> float:
        """Kelly partiel à 50%."""
        return self.KELLY_FRACTION * self.kelly_full(prob, odd)

    def edge(self, prob_ai: float, prob_implied: float) -> float:
        """
        Edge = (prob_IA - prob_implicite) / prob_implicite.
        prob_implicite = 1 / odd (sans marge).
        """
        if prob_implied <= 0:
            return 0.0
        return (prob_ai - prob_implied) / prob_implied

    def implied_prob(self, odd: float) -> float:
        """Probabilité implicite d'une cote (sans marge bookmaker)."""
        if odd <= 1.0:
            return 1.0
        return 1.0 / odd

    def calculate(
        self,
        bankroll: float,
        prob_ai: float,
        odd: float,
        is_combined: bool = False,
    ) -> StakeResult:
        """
        Calcule la mise pour un pari simple.

        Formule hybride :
            base = bankroll × 0.02
            kelly_50 = KELLY_FRACTION × kelly_full
            ajustement = min(kelly_50 / base, 1.0)
            mise = base × (1 + ajustement)
            plafonnée à [min_pct, max_pct] × bankroll

        Pour les combinés : mise fixe de 1%.
        """
        if is_combined:
            stake = bankroll * self.COMBINED_STAKE_PCT
            return StakeResult(
                stake=round(stake, 0),
                stake_pct=self.COMBINED_STAKE_PCT,
                kelly_full=0.0,
                kelly_half=0.0,
                base_stake=stake,
                edge=self.edge(prob_ai, self.implied_prob(odd)),
                odd=odd,
                bankroll=bankroll,
            )

        base_stake = bankroll * self.BASE_PCT
        kf = self.kelly_full(prob_ai, odd)
        kh = self.kelly_half(prob_ai, odd)

        # Ajustement : kelly_half ramené à la même échelle que base_stake
        kelly_stake = kh * bankroll

        # Mise = base + (kelly - base) × 0.5, soit interpolation entre base et kelly
        if kelly_stake > base_stake:
            adj_factor = min((kelly_stake - base_stake) / base_stake, 1.0)
            raw_stake = base_stake * (1 + adj_factor)
        else:
            # Kelly plus conservateur que base → on réduit légèrement
            raw_stake = base_stake * max(kelly_stake / base_stake, 0.5)

        # Plafonnement entre 1% et 4% de la bankroll
        stake = max(bankroll * self.MIN_PCT, min(raw_stake, bankroll * self.MAX_PCT))

        edge_val = self.edge(prob_ai, self.implied_prob(odd))

        return StakeResult(
            stake=round(stake, 0),
            stake_pct=stake / bankroll,
            kelly_full=kf,
            kelly_half=kh,
            base_stake=base_stake,
            edge=edge_val,
            odd=odd,
            bankroll=bankroll,
        )

    def validate_bet(
        self,
        prob_ai: float,
        odd: float,
        is_combined: bool = False,
        edge_threshold_simple: float = 0.07,
        edge_threshold_combined: float = 0.10,
    ) -> tuple[bool, str]:
        """
        Valide si un pari passe les filtres de qualité.

        Retourne (is_valid, reason).
        """
        if odd <= 1.01:
            return False, "Cote trop basse"

        if prob_ai <= 0 or prob_ai >= 1:
            return False, "Probabilité invalide"

        prob_imp = self.implied_prob(odd)
        edge_val = self.edge(prob_ai, prob_imp)
        threshold = edge_threshold_combined if is_combined else edge_threshold_simple

        if edge_val < threshold:
            return False, f"Edge insuffisant : {edge_val:.1%} < {threshold:.1%}"

        # Valeur attendue positive obligatoire
        ev = prob_ai * (odd - 1) - (1 - prob_ai)
        if ev <= 0:
            return False, f"EV négative : {ev:.4f}"

        return True, "OK"

    def validate_combined(
        self,
        prob_ai_1: float,
        odd_1: float,
        league_1: str,
        prob_ai_2: float,
        odd_2: float,
        league_2: str,
    ) -> tuple[bool, str]:
        """Validation spécifique pour les combinés 2 sélections."""
        if league_1 == league_2:
            return False, "Combiné refusé : même ligue (corrélation possible)"

        valid_1, reason_1 = self.validate_bet(prob_ai_1, odd_1, is_combined=True)
        if not valid_1:
            return False, f"Sélection 1 : {reason_1}"

        valid_2, reason_2 = self.validate_bet(prob_ai_2, odd_2, is_combined=True)
        if not valid_2:
            return False, f"Sélection 2 : {reason_2}"

        return True, "OK"

    def expected_value(self, prob_ai: float, odd: float) -> float:
        """Valeur attendue normalisée par unité misée."""
        return prob_ai * (odd - 1) - (1 - prob_ai)

    def log_stake(self, result: StakeResult, match: str, market: str) -> None:
        logger.info(
            f"[MISE] {match} | {market} | "
            f"Edge={result.edge:.1%} | Cote={result.odd:.2f} | "
            f"Mise={result.stake:.0f} CFA ({result.stake_pct:.1%}) | "
            f"Kelly50={result.kelly_half:.3f}"
        )
