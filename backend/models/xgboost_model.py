"""
Modèle XGBoost pour la prédiction de résultats de matchs de football.
Features : forme récente, xG moyen, H2H, domicile/extérieur, classement, repos.
"""
import os
import pickle
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger
from sklearn.calibration import CalibratedClassifierCV
from sklearn.model_selection import StratifiedKFold
from sklearn.preprocessing import LabelEncoder
from xgboost import XGBClassifier


@dataclass
class XGBPrediction:
    """Probabilités XGBoost pour les 3 marchés principaux."""
    # 1X2
    prob_home: float
    prob_draw: float
    prob_away: float
    # Over/Under 2.5
    prob_over_2_5: float
    prob_under_2_5: float
    # BTTS
    prob_btts_yes: float
    prob_btts_no: float
    confidence: float  # Confiance globale du modèle (entropie inverse)


class FeatureBuilder:
    """Construit les features XGBoost à partir de l'historique des matchs."""

    def build_match_features(
        self,
        home_team: str,
        away_team: str,
        match_date: str,
        history: list[dict],
        standings: Optional[dict] = None,
    ) -> dict:
        """
        Construit le vecteur de features pour un match.

        Args:
            history: liste de matchs passés (tous résultats confondus)
            standings: classements actuels {team: {rank, points, gd}}
        """
        home_h = self._get_team_history(home_team, history, match_date, n=10)
        away_h = self._get_team_history(away_team, history, match_date, n=10)
        h2h = self._get_h2h(home_team, away_team, history, match_date, n=5)

        feats = {}

        # --- Forme 5 derniers matchs ---
        for prefix, team_h in [("home", home_h[:5]), ("away", away_h[:5])]:
            wins = sum(1 for m in team_h if self._won(m, prefix == "home" and m.get("home_team") == home_team if prefix == "home" else m.get("home_team") == away_team))
            draws = sum(1 for m in team_h if m.get("score_home") == m.get("score_away"))
            points = wins * 3 + draws
            feats[f"{prefix}_form_points"] = points / max(len(team_h), 1)
            feats[f"{prefix}_form_wins"] = wins / max(len(team_h), 1)
            feats[f"{prefix}_recent_matches"] = len(team_h)

        # --- Buts marqués/encaissés (10 matchs) ---
        for prefix, team_h, team_name in [("home", home_h, home_team), ("away", away_h, away_team)]:
            scored = []
            conceded = []
            for m in team_h:
                if m.get("home_team") == team_name:
                    scored.append(m.get("score_home", 0) or 0)
                    conceded.append(m.get("score_away", 0) or 0)
                else:
                    scored.append(m.get("score_away", 0) or 0)
                    conceded.append(m.get("score_home", 0) or 0)
            feats[f"{prefix}_avg_scored"] = float(np.mean(scored)) if scored else 1.2
            feats[f"{prefix}_avg_conceded"] = float(np.mean(conceded)) if conceded else 1.0
            feats[f"{prefix}_clean_sheets"] = sum(1 for c in conceded if c == 0) / max(len(conceded), 1)

        # --- xG moyen (si disponible, sinon buts comme proxy) ---
        feats["home_xg_avg"] = feats["home_avg_scored"]  # Proxy si xG non dispo
        feats["away_xg_avg"] = feats["away_avg_scored"]

        # --- H2H ---
        home_h2h_wins = sum(1 for m in h2h if m.get("home_team") == home_team and (m.get("score_home", 0) or 0) > (m.get("score_away", 0) or 0))
        away_h2h_wins = sum(1 for m in h2h if m.get("away_team") == away_team and (m.get("score_away", 0) or 0) > (m.get("score_home", 0) or 0))
        feats["h2h_home_wins"] = home_h2h_wins / max(len(h2h), 1)
        feats["h2h_away_wins"] = away_h2h_wins / max(len(h2h), 1)
        feats["h2h_avg_total_goals"] = float(np.mean([
            (m.get("score_home", 0) or 0) + (m.get("score_away", 0) or 0) for m in h2h
        ])) if h2h else 2.4
        feats["h2h_count"] = len(h2h)

        # --- Classement (si disponible) ---
        if standings:
            home_s = standings.get(home_team, {})
            away_s = standings.get(away_team, {})
            feats["home_rank"] = home_s.get("rank", 10) / 20.0
            feats["away_rank"] = away_s.get("rank", 10) / 20.0
            feats["rank_diff"] = feats["home_rank"] - feats["away_rank"]
            feats["home_points"] = home_s.get("points", 0) / 100.0
            feats["away_points"] = away_s.get("points", 0) / 100.0
        else:
            feats["home_rank"] = 0.5
            feats["away_rank"] = 0.5
            feats["rank_diff"] = 0.0
            feats["home_points"] = 0.5
            feats["away_points"] = 0.5

        # --- Jours de repos ---
        feats["home_days_rest"] = self._days_rest(home_team, home_h, match_date)
        feats["away_days_rest"] = self._days_rest(away_team, away_h, match_date)
        feats["rest_advantage"] = feats["home_days_rest"] - feats["away_days_rest"]

        # --- Avantage domicile ---
        home_home_h = [m for m in home_h if m.get("home_team") == home_team]
        feats["home_home_win_rate"] = self._win_rate(home_home_h, home_team, as_home=True)
        away_away_h = [m for m in away_h if m.get("away_team") == away_team]
        feats["away_away_win_rate"] = self._win_rate(away_away_h, away_team, as_home=False)

        return feats

    def _get_team_history(self, team: str, history: list[dict], before_date: str, n: int = 10) -> list[dict]:
        """Retourne les n derniers matchs d'une équipe avant une date."""
        team_matches = [
            m for m in history
            if (m.get("home_team") == team or m.get("away_team") == team)
            and m.get("match_date", "") < before_date
            and m.get("status") == "finished"
        ]
        return sorted(team_matches, key=lambda x: x.get("match_date", ""), reverse=True)[:n]

    def _get_h2h(self, home: str, away: str, history: list[dict], before_date: str, n: int = 5) -> list[dict]:
        """Retourne les n derniers H2H entre deux équipes."""
        h2h = [
            m for m in history
            if {m.get("home_team"), m.get("away_team")} == {home, away}
            and m.get("match_date", "") < before_date
            and m.get("status") == "finished"
        ]
        return sorted(h2h, key=lambda x: x.get("match_date", ""), reverse=True)[:n]

    def _won(self, match: dict, is_home: bool) -> bool:
        gh = match.get("score_home", 0) or 0
        ga = match.get("score_away", 0) or 0
        return gh > ga if is_home else ga > gh

    def _win_rate(self, matches: list[dict], team: str, as_home: bool) -> float:
        if not matches:
            return 0.4
        wins = sum(1 for m in matches if self._won(m, as_home))
        return wins / len(matches)

    def _days_rest(self, team: str, history: list[dict], match_date: str) -> float:
        """Jours depuis le dernier match."""
        if not history:
            return 7.0
        try:
            last = pd.Timestamp(history[0].get("match_date", match_date))
            current = pd.Timestamp(match_date)
            days = (current - last).days
            return float(min(days, 14))  # Plafonné à 14 jours
        except Exception:
            return 7.0


FEATURE_COLUMNS = [
    "home_form_points", "home_form_wins", "home_recent_matches",
    "away_form_points", "away_form_wins", "away_recent_matches",
    "home_avg_scored", "home_avg_conceded", "home_clean_sheets",
    "away_avg_scored", "away_avg_conceded", "away_clean_sheets",
    "home_xg_avg", "away_xg_avg",
    "h2h_home_wins", "h2h_away_wins", "h2h_avg_total_goals", "h2h_count",
    "home_rank", "away_rank", "rank_diff", "home_points", "away_points",
    "home_days_rest", "away_days_rest", "rest_advantage",
    "home_home_win_rate", "away_away_win_rate",
]


class XGBoostPredictor:
    """
    Prédicteur XGBoost avec calibration des probabilités.
    Trois modèles séparés : 1X2, Over/Under 2.5, BTTS.
    """

    MODEL_PATH = "backend/models/saved/"

    def __init__(self):
        self.model_1x2: Optional[CalibratedClassifierCV] = None
        self.model_ou: Optional[CalibratedClassifierCV] = None
        self.model_btts: Optional[CalibratedClassifierCV] = None
        self.feature_builder = FeatureBuilder()
        self.is_fitted = False
        self.model_version = "v1.0"

    def _build_xgb(self) -> XGBClassifier:
        return XGBClassifier(
            n_estimators=300,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            min_child_weight=3,
            reg_alpha=0.1,
            reg_lambda=1.0,
            use_label_encoder=False,
            eval_metric="mlogloss",
            random_state=42,
            n_jobs=-1,
        )

    def _prepare_dataset(self, matches: list[dict], history: list[dict]) -> tuple[pd.DataFrame, dict]:
        """Construit le dataset d'entraînement à partir de l'historique."""
        rows = []
        labels_1x2 = []
        labels_ou = []
        labels_btts = []

        for m in matches:
            if m.get("status") != "finished":
                continue
            gh = m.get("score_home")
            ga = m.get("score_away")
            if gh is None or ga is None:
                continue

            try:
                feats = self.feature_builder.build_match_features(
                    m["home_team"], m["away_team"], m["match_date"], history
                )
            except Exception as e:
                logger.debug(f"Feature error pour {m.get('home_team')} vs {m.get('away_team')}: {e}")
                continue

            rows.append(feats)

            # Label 1X2 : 0=home, 1=draw, 2=away
            if gh > ga:
                labels_1x2.append(0)
            elif gh == ga:
                labels_1x2.append(1)
            else:
                labels_1x2.append(2)

            # Over/Under 2.5 : 0=under, 1=over
            labels_ou.append(1 if gh + ga > 2 else 0)

            # BTTS : 0=no, 1=yes
            labels_btts.append(1 if gh > 0 and ga > 0 else 0)

        df = pd.DataFrame(rows, columns=FEATURE_COLUMNS)
        df = df.fillna(0.0)

        return df, {
            "1x2": labels_1x2,
            "ou": labels_ou,
            "btts": labels_btts,
        }

    def fit(self, matches: list[dict], history: Optional[list[dict]] = None) -> "XGBoostPredictor":
        """
        Entraîne les 3 modèles XGBoost avec calibration Platt.
        matches : liste de matchs terminés à utiliser comme labels.
        history : historique complet pour les features (si None, utilise matches).
        """
        if history is None:
            history = matches

        logger.info(f"Construction du dataset XGBoost sur {len(matches)} matchs...")
        X, labels = self._prepare_dataset(matches, history)

        if len(X) < 50:
            raise ValueError(f"Pas assez de données pour l'entraînement : {len(X)} matchs")

        logger.info(f"Dataset : {len(X)} lignes, {len(FEATURE_COLUMNS)} features")

        cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)

        for name, label_key, attr in [
            ("1X2", "1x2", "model_1x2"),
            ("Over/Under", "ou", "model_ou"),
            ("BTTS", "btts", "model_btts"),
        ]:
            y = np.array(labels[label_key])
            xgb = self._build_xgb()
            calibrated = CalibratedClassifierCV(xgb, cv=cv, method="isotonic")
            calibrated.fit(X, y)
            setattr(self, attr, calibrated)
            logger.info(f"Modèle {name} entraîné et calibré")

        self.is_fitted = True
        return self

    def predict(
        self,
        home_team: str,
        away_team: str,
        match_date: str,
        history: list[dict],
        standings: Optional[dict] = None,
    ) -> XGBPrediction:
        """Prédit les probabilités pour un match."""
        if not self.is_fitted:
            raise RuntimeError("XGBoost non entraîné.")

        feats = self.feature_builder.build_match_features(
            home_team, away_team, match_date, history, standings
        )
        X = pd.DataFrame([feats], columns=FEATURE_COLUMNS).fillna(0.0)

        # 1X2
        proba_1x2 = self.model_1x2.predict_proba(X)[0]
        # Ordre : [home(0), draw(1), away(2)] selon l'encodage
        classes_1x2 = list(self.model_1x2.classes_)
        p_home = proba_1x2[classes_1x2.index(0)] if 0 in classes_1x2 else 1/3
        p_draw = proba_1x2[classes_1x2.index(1)] if 1 in classes_1x2 else 1/3
        p_away = proba_1x2[classes_1x2.index(2)] if 2 in classes_1x2 else 1/3

        # Over/Under
        proba_ou = self.model_ou.predict_proba(X)[0]
        classes_ou = list(self.model_ou.classes_)
        p_over = proba_ou[classes_ou.index(1)] if 1 in classes_ou else 0.5
        p_under = 1 - p_over

        # BTTS
        proba_btts = self.model_btts.predict_proba(X)[0]
        classes_btts = list(self.model_btts.classes_)
        p_btts_yes = proba_btts[classes_btts.index(1)] if 1 in classes_btts else 0.5
        p_btts_no = 1 - p_btts_yes

        # Confiance : moyenne inverse de l'entropie normalisée
        def entropy_confidence(probs):
            probs = np.clip(probs, 1e-10, 1)
            n = len(probs)
            H = -np.sum(probs * np.log(probs))
            H_max = np.log(n)
            return float(1 - H / H_max) if H_max > 0 else 0.5

        confidence = np.mean([
            entropy_confidence(proba_1x2),
            entropy_confidence(proba_ou),
            entropy_confidence(proba_btts),
        ])

        return XGBPrediction(
            prob_home=float(p_home),
            prob_draw=float(p_draw),
            prob_away=float(p_away),
            prob_over_2_5=float(p_over),
            prob_under_2_5=float(p_under),
            prob_btts_yes=float(p_btts_yes),
            prob_btts_no=float(p_btts_no),
            confidence=float(confidence),
        )

    def save(self, path: Optional[str] = None) -> str:
        """Sauvegarde le modèle sur disque."""
        save_path = path or self.MODEL_PATH
        os.makedirs(save_path, exist_ok=True)
        filepath = os.path.join(save_path, f"xgboost_{self.model_version}.pkl")
        with open(filepath, "wb") as f:
            pickle.dump({
                "model_1x2": self.model_1x2,
                "model_ou": self.model_ou,
                "model_btts": self.model_btts,
                "model_version": self.model_version,
                "is_fitted": self.is_fitted,
            }, f)
        logger.info(f"Modèle XGBoost sauvegardé : {filepath}")
        return filepath

    def load(self, path: Optional[str] = None) -> "XGBoostPredictor":
        """Charge le modèle depuis disque."""
        load_path = path or self.MODEL_PATH
        filepath = os.path.join(load_path, f"xgboost_{self.model_version}.pkl")
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"Modèle introuvable : {filepath}")
        with open(filepath, "rb") as f:
            data = pickle.load(f)
        self.model_1x2 = data["model_1x2"]
        self.model_ou = data["model_ou"]
        self.model_btts = data["model_btts"]
        self.model_version = data["model_version"]
        self.is_fitted = data["is_fitted"]
        logger.info(f"Modèle XGBoost chargé : {filepath}")
        return self
