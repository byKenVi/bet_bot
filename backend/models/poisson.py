"""
Modèle de Poisson pour l'estimation des buts attendus et probabilités de marchés.
Utilise la régression de Dixon-Coles pour corriger la dépendance entre scores faibles.
"""
import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from loguru import logger
from scipy.optimize import minimize
from scipy.stats import poisson


@dataclass
class MatchProbabilities:
    """Probabilités calculées pour tous les marchés d'un match."""
    lambda_home: float
    lambda_away: float
    prob_home_win: float
    prob_draw: float
    prob_away_win: float
    prob_over_2_5: float
    prob_under_2_5: float
    prob_btts_yes: float
    prob_btts_no: float
    score_matrix: list[list[float]] = field(default_factory=list)


class DixonColesPoisson:
    """
    Modèle de Poisson avec correction Dixon-Coles pour les scores faibles (0-0, 1-0, 0-1, 1-1).
    Le paramètre rho corrige la sous/sur-représentation de ces scores dans les données réelles.
    """

    MAX_GOALS = 10  # Matrice de scores jusqu'à 10 buts par équipe

    def __init__(self, rho: float = -0.13):
        # rho légèrement négatif : Dixon & Coles (1997) estiment ~-0.13
        self.rho = rho
        self.team_attack: dict[str, float] = {}
        self.team_defense: dict[str, float] = {}
        self.home_advantage: float = 1.0
        self.is_fitted = False

    def _tau(self, x: int, y: int, lam: float, mu: float) -> float:
        """Correction Dixon-Coles pour les scores faibles."""
        if x == 0 and y == 0:
            return 1 - lam * mu * self.rho
        elif x == 0 and y == 1:
            return 1 + lam * self.rho
        elif x == 1 and y == 0:
            return 1 + mu * self.rho
        elif x == 1 and y == 1:
            return 1 - self.rho
        return 1.0

    def _neg_log_likelihood(self, params: np.ndarray, matches: list[dict], teams: list[str]) -> float:
        """Fonction de coût : log-vraisemblance négative."""
        n_teams = len(teams)
        team_idx = {t: i for i, t in enumerate(teams)}

        attack = params[:n_teams]
        defense = params[n_teams:2 * n_teams]
        home_adv = params[2 * n_teams]
        rho = params[2 * n_teams + 1]

        # Contrainte de somme nulle sur les attaques (identifiabilité)
        attack = attack - np.mean(attack)

        log_lik = 0.0
        for m in matches:
            h_idx = team_idx.get(m["home_team"])
            a_idx = team_idx.get(m["away_team"])
            if h_idx is None or a_idx is None:
                continue

            lam = math.exp(attack[h_idx] - defense[a_idx] + home_adv)
            mu = math.exp(attack[a_idx] - defense[h_idx])

            g_h, g_a = int(m["score_home"]), int(m["score_away"])
            tau = self._tau_rho(g_h, g_a, lam, mu, rho)
            if tau <= 0:
                tau = 1e-10

            log_lik += (
                math.log(tau)
                + math.log(poisson.pmf(g_h, lam) + 1e-10)
                + math.log(poisson.pmf(g_a, mu) + 1e-10)
            )

        return -log_lik

    def _tau_rho(self, x: int, y: int, lam: float, mu: float, rho: float) -> float:
        if x == 0 and y == 0:
            return 1 - lam * mu * rho
        elif x == 0 and y == 1:
            return 1 + lam * rho
        elif x == 1 and y == 0:
            return 1 + mu * rho
        elif x == 1 and y == 1:
            return 1 - rho
        return 1.0

    def fit(self, matches: list[dict]) -> "DixonColesPoisson":
        """
        Entraîne le modèle sur l'historique des matchs.
        Chaque match doit avoir : home_team, away_team, score_home, score_away.
        """
        teams = sorted(set(
            [m["home_team"] for m in matches] + [m["away_team"] for m in matches]
        ))
        n = len(teams)
        logger.info(f"Entraînement Poisson sur {len(matches)} matchs, {n} équipes")

        # Valeurs initiales : attaque/défense à 0, home_advantage ~0.3, rho ~-0.13
        x0 = np.zeros(2 * n + 2)
        x0[2 * n] = 0.3
        x0[2 * n + 1] = -0.13

        bounds = (
            [(-3, 3)] * n          # attack
            + [(-3, 3)] * n        # defense
            + [(0, 1)]             # home_advantage
            + [(-0.5, 0.5)]        # rho
        )

        result = minimize(
            self._neg_log_likelihood,
            x0,
            args=(matches, teams),
            method="L-BFGS-B",
            bounds=bounds,
            options={"maxiter": 500, "ftol": 1e-9},
        )

        if not result.success:
            logger.warning(f"Convergence Poisson non atteinte : {result.message}")

        params = result.x
        n_teams = len(teams)
        attack = params[:n_teams] - np.mean(params[:n_teams])
        defense = params[n_teams:2 * n_teams]

        self.team_attack = {t: float(attack[i]) for i, t in enumerate(teams)}
        self.team_defense = {t: float(defense[i]) for i, t in enumerate(teams)}
        self.home_advantage = float(params[2 * n_teams])
        self.rho = float(params[2 * n_teams + 1])
        self.is_fitted = True

        logger.info(f"Poisson entraîné. Home advantage={self.home_advantage:.3f}, rho={self.rho:.3f}")
        return self

    def predict_lambdas(
        self,
        home_team: str,
        away_team: str,
        home_attack_override: Optional[float] = None,
        away_attack_override: Optional[float] = None,
    ) -> tuple[float, float]:
        """Calcule les λ (buts attendus) pour chaque équipe."""
        # Valeurs par défaut pour équipes inconnues : moyenne du modèle
        ha = home_attack_override if home_attack_override is not None else self.team_attack.get(home_team, 0.0)
        hd = self.team_defense.get(home_team, 0.0)
        aa = away_attack_override if away_attack_override is not None else self.team_attack.get(away_team, 0.0)
        ad = self.team_defense.get(away_team, 0.0)

        lambda_home = math.exp(ha - ad + self.home_advantage)
        lambda_away = math.exp(aa - hd)
        return lambda_home, lambda_away

    def compute_score_matrix(self, lambda_home: float, lambda_away: float) -> np.ndarray:
        """
        Matrice de probabilités pour chaque score (i, j) avec correction Dixon-Coles.
        Retourne une matrice (MAX_GOALS+1) x (MAX_GOALS+1).
        """
        n = self.MAX_GOALS + 1
        matrix = np.zeros((n, n))

        for i in range(n):
            for j in range(n):
                tau = self._tau(i, j, lambda_home, lambda_away)
                matrix[i, j] = (
                    tau
                    * poisson.pmf(i, lambda_home)
                    * poisson.pmf(j, lambda_away)
                )

        # Normaliser pour que la somme = 1
        total = matrix.sum()
        if total > 0:
            matrix /= total

        return matrix

    def predict(self, home_team: str, away_team: str) -> MatchProbabilities:
        """Calcule toutes les probabilités pour un match."""
        if not self.is_fitted:
            raise RuntimeError("Le modèle Poisson n'est pas encore entraîné.")

        lambda_home, lambda_away = self.predict_lambdas(home_team, away_team)
        matrix = self.compute_score_matrix(lambda_home, lambda_away)
        n = self.MAX_GOALS + 1

        prob_home = 0.0
        prob_draw = 0.0
        prob_away = 0.0
        prob_over = 0.0
        prob_btts_yes = 0.0

        for i in range(n):
            for j in range(n):
                p = matrix[i, j]
                if i > j:
                    prob_home += p
                elif i == j:
                    prob_draw += p
                else:
                    prob_away += p

                if i + j > 2.5:
                    prob_over += p

                if i > 0 and j > 0:
                    prob_btts_yes += p

        return MatchProbabilities(
            lambda_home=lambda_home,
            lambda_away=lambda_away,
            prob_home_win=float(np.clip(prob_home, 0, 1)),
            prob_draw=float(np.clip(prob_draw, 0, 1)),
            prob_away_win=float(np.clip(prob_away, 0, 1)),
            prob_over_2_5=float(np.clip(prob_over, 0, 1)),
            prob_under_2_5=float(np.clip(1 - prob_over, 0, 1)),
            prob_btts_yes=float(np.clip(prob_btts_yes, 0, 1)),
            prob_btts_no=float(np.clip(1 - prob_btts_yes, 0, 1)),
            score_matrix=matrix.tolist(),
        )

    def get_team_strength(self, team: str) -> dict:
        """Retourne les paramètres force/défense d'une équipe."""
        return {
            "team": team,
            "attack": self.team_attack.get(team),
            "defense": self.team_defense.get(team),
        }

    def to_dict(self) -> dict:
        """Sérialise le modèle pour persistance."""
        return {
            "team_attack": self.team_attack,
            "team_defense": self.team_defense,
            "home_advantage": self.home_advantage,
            "rho": self.rho,
            "is_fitted": self.is_fitted,
        }

    def from_dict(self, data: dict) -> "DixonColesPoisson":
        """Restaure le modèle depuis un dictionnaire."""
        self.team_attack = data["team_attack"]
        self.team_defense = data["team_defense"]
        self.home_advantage = data["home_advantage"]
        self.rho = data["rho"]
        self.is_fitted = data["is_fitted"]
        return self
