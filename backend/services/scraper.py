"""
Scraper API-Football (plan gratuit, 100 req/jour).
Gère le budget de requêtes, le retry x3, et le cache local.
"""
import asyncio
import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import httpx
from loguru import logger

API_BASE = "https://v3.football.api-sports.io"

# Ligues couvertes par phase
PHASE_1_LEAGUES = {
    "UEFA Nations League": 5,
    "MLS": 253,
    "Brasileirao Serie A": 71,
    "Liga Profesional Argentina": 128,
    "Copa America": 9,
    "Gold Cup": 16,
}

MAJOR_LEAGUES = {
    "Premier League": 39,
    "Ligue 1": 61,
    "Serie A": 135,
    "Bundesliga": 78,
    "La Liga": 140,
}

SEASON_2024 = 2024
SEASON_2025 = 2025

CACHE_DIR = Path("backend/.cache")
REQUEST_LOG = CACHE_DIR / "request_log.json"
DAILY_LIMIT = 95  # Garde 5 de marge sur les 100


class QuotaExceededError(Exception):
    pass


class APIFootballScraper:
    """
    Client API-Football avec :
    - Gestion du quota journalier (95 req/j)
    - Retry x3 avec backoff exponentiel
    - Cache local JSON (TTL configurable)
    - Fallback gracieux sur erreur
    """

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.environ["API_FOOTBALL_KEY"]
        self.headers = {
            "x-apisports-key": self.api_key,
            "x-rapidapi-host": "v3.football.api-sports.io",
        }
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self._load_request_log()

    # ── Quota ──────────────────────────────────────────────────────────────

    def _load_request_log(self):
        today = date.today().isoformat()
        if REQUEST_LOG.exists():
            data = json.loads(REQUEST_LOG.read_text())
            if data.get("date") == today:
                self._requests_today = data.get("count", 0)
                return
        self._requests_today = 0
        self._save_request_log()

    def _save_request_log(self):
        REQUEST_LOG.write_text(json.dumps({
            "date": date.today().isoformat(),
            "count": self._requests_today,
        }))

    def _check_quota(self):
        if self._requests_today >= DAILY_LIMIT:
            raise QuotaExceededError(
                f"Quota journalier atteint : {self._requests_today}/{DAILY_LIMIT}"
            )

    def _consume_quota(self):
        self._requests_today += 1
        self._save_request_log()
        logger.debug(f"API-Football : {self._requests_today}/{DAILY_LIMIT} req aujourd'hui")

    @property
    def remaining_quota(self) -> int:
        return max(0, DAILY_LIMIT - self._requests_today)

    # ── Cache ──────────────────────────────────────────────────────────────

    def _cache_path(self, endpoint: str, params: dict) -> Path:
        key = endpoint.replace("/", "_") + "_" + "_".join(f"{k}{v}" for k, v in sorted(params.items()))
        return CACHE_DIR / f"{key}.json"

    def _read_cache(self, path: Path, ttl_seconds: int = 3600) -> Optional[dict]:
        if not path.exists():
            return None
        mtime = path.stat().st_mtime
        if time.time() - mtime > ttl_seconds:
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_cache(self, path: Path, data: dict):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    # ── HTTP ───────────────────────────────────────────────────────────────

    async def _get(
        self,
        endpoint: str,
        params: dict,
        cache_ttl: int = 3600,
        retries: int = 3,
    ) -> dict:
        """GET avec cache + retry x3 + quota."""
        cache_path = self._cache_path(endpoint, params)
        cached = self._read_cache(cache_path, ttl_seconds=cache_ttl)
        if cached:
            logger.debug(f"Cache hit : {endpoint} {params}")
            return cached

        self._check_quota()

        url = f"{API_BASE}/{endpoint}"
        last_error = None

        for attempt in range(1, retries + 1):
            try:
                async with httpx.AsyncClient(timeout=15) as client:
                    resp = await client.get(url, headers=self.headers, params=params)
                    resp.raise_for_status()
                    data = resp.json()
                    self._consume_quota()
                    self._write_cache(cache_path, data)
                    return data
            except httpx.HTTPStatusError as e:
                last_error = e
                if e.response.status_code == 429:
                    wait = 2 ** attempt * 5
                    logger.warning(f"Rate limit API-Football, attente {wait}s...")
                    await asyncio.sleep(wait)
                else:
                    logger.error(f"HTTP {e.response.status_code} : {endpoint}")
                    break
            except Exception as e:
                last_error = e
                wait = 2 ** attempt
                logger.warning(f"Tentative {attempt}/3 échouée ({e}), attente {wait}s...")
                await asyncio.sleep(wait)

        logger.error(f"Scraper : échec après {retries} tentatives pour {endpoint} — {last_error}")
        return {}

    # ── API Endpoints ──────────────────────────────────────────────────────

    async def get_fixtures(
        self,
        league_id: int,
        season: int,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[dict]:
        """Récupère les matchs d'une ligue/saison."""
        params = {"league": league_id, "season": season}
        if from_date:
            params["from"] = from_date
        if to_date:
            params["to"] = to_date
        if status:
            params["status"] = status

        # Cache court (5 min) pour les matchs du jour, long (24h) pour l'historique
        ttl = 300 if from_date == date.today().isoformat() else 86400

        data = await self._get("fixtures", params, cache_ttl=ttl)
        return data.get("response", [])

    async def get_odds(self, fixture_id: int) -> list[dict]:
        """Récupère les cotes d'un match."""
        data = await self._get("odds", {"fixture": fixture_id}, cache_ttl=600)
        return data.get("response", [])

    async def get_standings(self, league_id: int, season: int) -> list[dict]:
        """Classement d'une ligue."""
        data = await self._get(
            "standings",
            {"league": league_id, "season": season},
            cache_ttl=3600,
        )
        try:
            return data["response"][0]["league"]["standings"][0]
        except (KeyError, IndexError):
            return []

    async def get_fixture_statistics(self, fixture_id: int) -> dict:
        """Statistiques d'un match (xG, tirs, etc.)."""
        data = await self._get("fixtures/statistics", {"fixture": fixture_id}, cache_ttl=86400)
        return data.get("response", {})

    async def check_status(self) -> dict:
        """Vérifie le statut de l'API et le quota restant."""
        data = await self._get("status", {}, cache_ttl=60)
        return data.get("response", {})

    # ── Helpers domaine ────────────────────────────────────────────────────

    async def get_today_fixtures(self, phase: str = "phase_1") -> list[dict]:
        """Matchs du jour pour la phase active."""
        leagues = PHASE_1_LEAGUES if phase == "phase_1" else MAJOR_LEAGUES
        today = date.today().isoformat()
        all_fixtures = []

        for name, league_id in leagues.items():
            if self.remaining_quota < 2:
                logger.warning("Quota insuffisant pour continuer")
                break
            season = SEASON_2025
            fixtures = await self.get_fixtures(
                league_id, season, from_date=today, to_date=today
            )
            for f in fixtures:
                f["_league_name"] = name
            all_fixtures.extend(fixtures)

        return all_fixtures

    async def get_historical_data(
        self,
        league_id: int,
        season: int = SEASON_2024,
    ) -> list[dict]:
        """Historique complet d'une saison pour l'entraînement."""
        return await self.get_fixtures(league_id, season, status="FT")

    async def get_all_training_data(self) -> list[dict]:
        """
        Télécharge l'historique 2024/2025 des 5 ligues majeures.
        Coûte 5 requêtes (une par ligue). Résultat mis en cache 24h.
        """
        all_data = []
        for name, league_id in MAJOR_LEAGUES.items():
            if self.remaining_quota < 1:
                logger.warning(f"Quota épuisé, skip {name}")
                continue
            logger.info(f"Téléchargement historique {name} 2024/2025...")
            fixtures = await self.get_historical_data(league_id, SEASON_2024)
            for f in fixtures:
                f["_league_name"] = name
            all_data.extend(fixtures)
            logger.info(f"{name} : {len(fixtures)} matchs")
            await asyncio.sleep(0.5)  # Respecter le rate limit
        return all_data

    def parse_fixture(self, raw: dict) -> dict:
        """Normalise un fixture API-Football vers le format interne."""
        fixture = raw.get("fixture", {})
        teams = raw.get("teams", {})
        goals = raw.get("goals", {})
        league = raw.get("league", {})

        status_map = {
            "NS": "scheduled", "TBD": "scheduled",
            "1H": "live", "HT": "live", "2H": "live", "ET": "live",
            "P": "live", "LIVE": "live",
            "FT": "finished", "AET": "finished", "PEN": "finished",
            "PST": "postponed", "CANC": "cancelled", "ABD": "cancelled",
        }
        api_status = fixture.get("status", {}).get("short", "NS")

        return {
            "api_match_id": fixture.get("id"),
            "home_team": teams.get("home", {}).get("name", ""),
            "away_team": teams.get("away", {}).get("name", ""),
            "league": league.get("name", raw.get("_league_name", "")),
            "match_date": fixture.get("date", ""),
            "status": status_map.get(api_status, "scheduled"),
            "score_home": goals.get("home"),
            "score_away": goals.get("away"),
            "season": str(league.get("season", SEASON_2025)),
        }

    def parse_odds(self, raw_odds: list[dict], fixture_id: int) -> list[dict]:
        """Extrait les cotes pour les marchés couverts."""
        results = []
        market_map = {
            "Match Winner": "1x2",
            "Goals Over/Under": "over_under_2_5",
            "Both Teams Score": "btts",
        }
        outcome_map = {
            "Home": "home", "Draw": "draw", "Away": "away",
            "Over 2.5": "over", "Under 2.5": "under",
            "Yes": "yes", "No": "no",
        }

        for bookmaker_data in raw_odds:
            bookmaker = bookmaker_data.get("bookmaker", {}).get("name", "unknown")
            for bet in bookmaker_data.get("bets", []):
                market_name = bet.get("name", "")
                if market_name not in market_map:
                    continue
                market = market_map[market_name]
                for value in bet.get("values", []):
                    outcome_raw = value.get("value", "")
                    odd_val = value.get("odd", None)
                    outcome = outcome_map.get(outcome_raw)
                    if outcome and odd_val:
                        try:
                            results.append({
                                "match_id": fixture_id,
                                "bookmaker": bookmaker,
                                "market": market,
                                "outcome": outcome,
                                "odd_value": float(odd_val),
                            })
                        except (ValueError, TypeError):
                            pass

        return results

    def parse_standings(self, raw: list[dict]) -> dict[str, dict]:
        """Normalise le classement vers {team_name: {rank, points, gd}}."""
        result = {}
        for entry in raw:
            team = entry.get("team", {}).get("name", "")
            if team:
                result[team] = {
                    "rank": entry.get("rank", 99),
                    "points": entry.get("points", 0),
                    "gd": entry.get("goalsDiff", 0),
                    "played": entry.get("all", {}).get("played", 0),
                    "wins": entry.get("all", {}).get("win", 0),
                }
        return result
