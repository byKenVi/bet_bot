"""
Modèle de Poisson Dixon-Coles sans scipy.
PMF calculée via math.lgamma, optimisation par Nelder-Mead pur Python.
"""
import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from loguru import logger


# ── PMF Poisson (remplace scipy.stats.poisson) ────────────────────────────────

def _poisson_pmf(k: int, lam: float) -> float:
    """Poisson PMF en log-espace pour stabilité numérique."""
    if lam <= 0.0:
        return 1.0 if k == 0 else 0.0
    log_p = -lam + k * math.log(max(lam, 1e-300)) - math.lgamma(k + 1)
    return math.exp(log_p)


# ── Nelder-Mead pur Python (remplace scipy.optimize.minimize) ─────────────────

def _nelder_mead(func, x0, bounds=None, max_iter=2000, ftol=1e-7, xtol=1e-7):
    """
    Algorithme de Nelder-Mead (simplex) sans dépendance externe.
    Identique à l'implémentation interne de scipy.
    """
    n = len(x0)
    alpha, gamma, rho, sigma = 1.0, 2.0, 0.5, 0.5

    def _clip(x):
        if bounds is None:
            return x.copy()
        result = x.copy()
        for i, (lo, hi) in enumerate(bounds):
            if lo is not None:
                result[i] = max(result[i], lo)
            if hi is not None:
                result[i] = min(result[i], hi)
        return result

    # Initialiser le simplex autour de x0
    simplex = [np.array(x0, dtype=float)]
    for i in range(n):
        xi = np.array(x0, dtype=float)
        xi[i] += 0.1 if abs(xi[i]) > 1e-8 else 0.05
        simplex.append(_clip(xi))

    fvals = [func(x) for x in simplex]

    for iteration in range(max_iter):
        # Trier par valeur croissante
        order = sorted(range(len(fvals)), key=lambda i: fvals[i])
        simplex = [simplex[i] for i in order]
        fvals = [fvals[i] for i in order]

        # Critère de convergence
        f_spread = max(fvals) - min(fvals)
        x_spread = np.max(np.abs(np.array(simplex[1:]) - simplex[0]))
        if f_spread < ftol and x_spread < xtol:
            break

        # Centroïde (sans le pire)
        xo = np.mean(simplex[:-1], axis=0)

        # Réflexion
        xr = _clip(xo + alpha * (xo - simplex[-1]))
        fr = func(xr)

        if fvals[0] <= fr < fvals[-2]:
            simplex[-1] = xr
            fvals[-1] = fr
        elif fr < fvals[0]:
            # Expansion
            xe = _clip(xo + gamma * (xr - xo))
            fe = func(xe)
            simplex[-1], fvals[-1] = (xe, fe) if fe < fr else (xr, fr)
        else:
            # Contraction
            xc = _clip(xo + rho * (simplex[-1] - xo))
            fc = func(xc)
            if fc < fvals[-1]:
                simplex[-1] = xc
                fvals[-1] = fc
            else:
                # Réduction (shrink)
                x_best = simplex[0]
                simplex = [x_best] + [
                    _clip(x_best + sigma * (x - x_best)) for x in simplex[1:]
                ]
                fvals = [fvals[0]] + [func(x) for x in simplex[1:]]

    class Result:
        pass

    r = Result()
    r.x = simplex[0]
    r.fun = fvals[0]
    r.success = True
    r.message = f"Nelder-Mead terminé après {iteration + 1} itérations"
    return r


# ── Modèle ────────────────────────────────────────────────────────────────────

@dataclass
class MatchProbabilities:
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
    Modèle de Poisson avec correction Dixon-Coles pour les scores faibles.
    Aucune dépendance scipy — optimisation Nelder-Mead natif.
    """

    MAX_GOALS = 10

    def __init__(self, rho: float = -0.13):
        self.rho = rho
        self.team_attack: dict[str, float] = {}
        self.team_defense: dict[str, float] = {}
        self.home_advantage: float = 0.3
        self.is_fitted = False

    def _tau(self, x: int, y: int, lam: float, mu: float, rho: float) -> float:
        if x == 0 and y == 0:
            return 1 - lam * mu * rho
        elif x == 0 and y == 1:
            return 1 + lam * rho
        elif x == 1 and y == 0:
            return 1 + mu * rho
        elif x == 1 and y == 1:
            return 1 - rho
        return 1.0

    def _neg_log_likelihood(self, params: np.ndarray, matches: list[dict], teams: list[str]) -> float:
        n = len(teams)
        idx = {t: i for i, t in enumerate(teams)}

        attack = params[:n] - np.mean(params[:n])
        defense = params[n:2 * n]
        home_adv = params[2 * n]
        rho = params[2 * n + 1]

        log_lik = 0.0
        for m in matches:
            hi = idx.get(m["home_team"])
            ai = idx.get(m["away_team"])
            if hi is None or ai is None:
                continue

            lam = math.exp(float(attack[hi]) - float(defense[ai]) + home_adv)
            mu = math.exp(float(attack[ai]) - float(defense[hi]))
            gh, ga = int(m["score_home"]), int(m["score_away"])

            tau = self._tau(gh, ga, lam, mu, rho)
            if tau <= 0:
                tau = 1e-10

            log_lik += (
                math.log(max(tau, 1e-300))
                + math.log(max(_poisson_pmf(gh, lam), 1e-300))
                + math.log(max(_poisson_pmf(ga, mu), 1e-300))
            )

        return -log_lik

    def fit(self, matches: list[dict]) -> "DixonColesPoisson":
        """Entraîne le modèle sur l'historique des matchs terminés."""
        teams = sorted(set(
            [m["home_team"] for m in matches] + [m["away_team"] for m in matches]
        ))
        n = len(teams)
        logger.info(f"Entraînement Poisson : {len(matches)} matchs, {n} équipes")

        x0 = np.zeros(2 * n + 2)
        x0[2 * n] = 0.3
        x0[2 * n + 1] = -0.13

        bounds = [(-3.0, 3.0)] * n + [(-3.0, 3.0)] * n + [(0.0, 1.0)] + [(-0.5, 0.5)]

        result = _nelder_mead(
            lambda p: self._neg_log_likelihood(p, matches, teams),
            x0,
            bounds=bounds,
            max_iter=3000,
        )

        params = result.x
        attack = params[:n] - np.mean(params[:n])
        defense = params[n:2 * n]

        self.team_attack = {t: float(attack[i]) for i, t in enumerate(teams)}
        self.team_defense = {t: float(defense[i]) for i, t in enumerate(teams)}
        self.home_advantage = float(params[2 * n])
        self.rho = float(params[2 * n + 1])
        self.is_fitted = True

        logger.info(f"Poisson entraîné. home_adv={self.home_advantage:.3f}, rho={self.rho:.3f}")
        return self

    def predict_lambdas(self, home_team: str, away_team: str) -> tuple[float, float]:
        ha = self.team_attack.get(home_team, 0.0)
        hd = self.team_defense.get(home_team, 0.0)
        aa = self.team_attack.get(away_team, 0.0)
        ad = self.team_defense.get(away_team, 0.0)
        lambda_home = math.exp(ha - ad + self.home_advantage)
        lambda_away = math.exp(aa - hd)
        return lambda_home, lambda_away

    def compute_score_matrix(self, lambda_home: float, lambda_away: float) -> np.ndarray:
        n = self.MAX_GOALS + 1
        matrix = np.zeros((n, n))
        for i in range(n):
            for j in range(n):
                tau = self._tau(i, j, lambda_home, lambda_away, self.rho)
                matrix[i, j] = tau * _poisson_pmf(i, lambda_home) * _poisson_pmf(j, lambda_away)
        total = matrix.sum()
        if total > 0:
            matrix /= total
        return matrix

    def predict(self, home_team: str, away_team: str) -> MatchProbabilities:
        if not self.is_fitted:
            raise RuntimeError("Modèle Poisson non entraîné.")

        lambda_home, lambda_away = self.predict_lambdas(home_team, away_team)
        matrix = self.compute_score_matrix(lambda_home, lambda_away)
        n = self.MAX_GOALS + 1

        prob_home = prob_draw = prob_away = prob_over = prob_btts = 0.0
        for i in range(n):
            for j in range(n):
                p = matrix[i, j]
                if i > j:
                    prob_home += p
                elif i == j:
                    prob_draw += p
                else:
                    prob_away += p
                if i + j > 2:
                    prob_over += p
                if i > 0 and j > 0:
                    prob_btts += p

        return MatchProbabilities(
            lambda_home=lambda_home,
            lambda_away=lambda_away,
            prob_home_win=float(np.clip(prob_home, 0, 1)),
            prob_draw=float(np.clip(prob_draw, 0, 1)),
            prob_away_win=float(np.clip(prob_away, 0, 1)),
            prob_over_2_5=float(np.clip(prob_over, 0, 1)),
            prob_under_2_5=float(np.clip(1 - prob_over, 0, 1)),
            prob_btts_yes=float(np.clip(prob_btts, 0, 1)),
            prob_btts_no=float(np.clip(1 - prob_btts, 0, 1)),
            score_matrix=matrix.tolist(),
        )

    def to_dict(self) -> dict:
        return {
            "team_attack": self.team_attack,
            "team_defense": self.team_defense,
            "home_advantage": self.home_advantage,
            "rho": self.rho,
            "is_fitted": self.is_fitted,
        }

    def from_dict(self, data: dict) -> "DixonColesPoisson":
        self.team_attack = data["team_attack"]
        self.team_defense = data["team_defense"]
        self.home_advantage = data["home_advantage"]
        self.rho = data["rho"]
        self.is_fitted = data["is_fitted"]
        return self
