"""
Service de notifications via Telegram Bot (gratuit, illimité).
Remplace Pushover. API simple : POST /sendMessage avec parse_mode=HTML.
"""
import os
from typing import Optional

import httpx
from loguru import logger

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"


class NotificationService:
    """
    Envoie des notifications Telegram vers iPhone.
    Variables requises : TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
    Retry x3, formatage HTML supporté.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        enabled: bool = True,
    ):
        self.token = token or os.environ.get("TELEGRAM_TOKEN", "")
        self.chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")
        self.enabled = enabled and bool(self.token) and bool(self.chat_id)

        if not self.enabled:
            logger.warning("Notifications Telegram désactivées (TELEGRAM_TOKEN ou TELEGRAM_CHAT_ID manquant)")

    async def _send(
        self,
        message: str,
        retries: int = 3,
        disable_notification: bool = False,
    ) -> bool:
        """Envoie un message Telegram avec retry x3."""
        if not self.enabled:
            logger.debug(f"[NOTIF SKIP] {message[:60]}...")
            return True

        url = TELEGRAM_API.format(token=self.token)
        payload = {
            "chat_id": self.chat_id,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "disable_notification": disable_notification,
        }

        for attempt in range(1, retries + 1):
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.post(url, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    if data.get("ok"):
                        logger.info(f"[NOTIF] Envoyée ({len(message)} chars)")
                        return True
                    else:
                        logger.warning(f"[NOTIF] Telegram erreur : {data.get('description')}")
            except Exception as e:
                if attempt < retries:
                    logger.warning(f"[NOTIF] Tentative {attempt}/{retries} échouée : {e}")
                else:
                    logger.error(f"[NOTIF] Échec après {retries} tentatives : {e}")
        return False

    # ── Notifications métier ───────────────────────────────────────────────

    async def notify_new_bet(
        self,
        home_team: str,
        away_team: str,
        league: str,
        market: str,
        outcome: str,
        edge: float,
        odd: float,
        stake: float,
        bankroll: float,
        phase: str = "phase_1",
    ) -> bool:
        """Nouveau pari détecté (toutes phases)."""
        market_labels = {
            "1x2": "1X2",
            "over_under_2_5": "O/U 2.5",
            "btts": "BTTS",
        }
        outcome_labels = {
            "home": f"Victoire {home_team}",
            "draw": "Match nul",
            "away": f"Victoire {away_team}",
            "over": "Over 2.5",
            "under": "Under 2.5",
            "yes": "BTTS Oui",
            "no": "BTTS Non",
        }

        phase_tags = {
            "phase_1": "🔵 Phase 1",
            "phase_2": "🟡 Phase 2",
            "phase_3": "🟢 Phase 3 — ARGENT RÉEL",
        }

        msg = (
            f"{phase_tags.get(phase, '⚽')} <b>Nouveau pari</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"⚽ <b>{home_team} vs {away_team}</b>\n"
            f"🏆 {league}\n"
            f"📊 {market_labels.get(market, market)} → <b>{outcome_labels.get(outcome, outcome)}</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"🎯 Cote : <b>{odd:.2f}</b>\n"
            f"📈 Edge : <b>{edge:.1%}</b>\n"
            f"💰 Mise : <b>{stake:,.0f} CFA</b>\n"
            f"🏦 Bankroll : {bankroll:,.0f} CFA"
        )
        return await self._send(msg)

    async def notify_bet_result(
        self,
        home_team: str,
        away_team: str,
        market: str,
        outcome: str,
        won: bool,
        profit_loss: float,
        bankroll: float,
        odd: float,
        stake: float,
    ) -> bool:
        """Résultat d'un pari réglé."""
        icon = "✅" if won else "❌"
        sign = "+" if profit_loss >= 0 else ""
        msg = (
            f"{icon} <b>{'Gagné' if won else 'Perdu'}</b> — {home_team} vs {away_team}\n"
            f"━━━━━━━━━━━━━━\n"
            f"📊 {market} / {outcome}\n"
            f"🎯 Cote : {odd:.2f} | Mise : {stake:,.0f} CFA\n"
            f"💵 P&L : <b>{sign}{profit_loss:,.0f} CFA</b>\n"
            f"🏦 Bankroll : {bankroll:,.0f} CFA"
        )
        return await self._send(msg)

    async def notify_daily_summary(
        self,
        date_str: str,
        bets_today: int,
        wins: int,
        losses: int,
        daily_pnl: float,
        bankroll: float,
        best_bet: Optional[dict] = None,
        phase: str = "phase_1",
    ) -> bool:
        """Résumé quotidien 22h."""
        sign = "+" if daily_pnl >= 0 else ""
        icon = "📈" if daily_pnl >= 0 else "📉"

        best_line = ""
        if best_bet:
            best_line = (
                f"\n🏆 Meilleur : {best_bet.get('match')} "
                f"({best_bet.get('outcome')}) "
                f"+{best_bet.get('profit', 0):,.0f} CFA"
            )

        msg = (
            f"{icon} <b>Bilan du {date_str}</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"🎯 Résultats : <b>{wins}W / {losses}L</b> sur {bets_today} paris\n"
            f"💵 P&L jour : <b>{sign}{daily_pnl:,.0f} CFA</b>\n"
            f"🏦 Bankroll : <b>{bankroll:,.0f} CFA</b>"
            f"{best_line}"
        )
        # Résumé silencieux (ne réveille pas)
        return await self._send(msg, disable_notification=True)

    async def notify_phase2_activated(self, leagues: list[str]) -> bool:
        """Alerte : bascule automatique vers Phase 2."""
        leagues_str = "\n  • ".join(leagues)
        msg = (
            f"🟡 <b>Phase 2 activée — Championnats majeurs !</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"Ligues détectées :\n  • {leagues_str}\n\n"
            f"⏱ Simulation de 14 jours lancée.\n"
            f"Tu recevras un rapport final à la fin."
        )
        return await self._send(msg)

    async def notify_phase3_eligible(
        self,
        roi: float,
        win_rate: float,
        max_drawdown: float,
        total_bets: int,
    ) -> bool:
        """Alerte : critères Phase 3 atteints, validation manuelle requise."""
        msg = (
            f"🟢 <b>Phase 3 disponible — Argent réel !</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"✅ ROI : <b>{roi:.1%}</b> (seuil ≥ 10%)\n"
            f"✅ Win rate : <b>{win_rate:.1%}</b> (seuil ≥ 55%)\n"
            f"✅ Max drawdown : <b>{max_drawdown:.1%}</b> (seuil ≤ 15%)\n"
            f"📊 Paris analysés : {total_bets}\n\n"
            f"👉 Rends-toi sur le dashboard pour activer Phase 3."
        )
        return await self._send(msg)

    async def notify_phase3_bet(
        self,
        home_team: str,
        away_team: str,
        league: str,
        market: str,
        outcome: str,
        edge: float,
        odd: float,
        stake: float,
        bankroll_reel: float,
    ) -> bool:
        """Phase 3 : notification de pari à placer manuellement (argent réel)."""
        market_labels = {"1x2": "1X2", "over_under_2_5": "O/U 2.5", "btts": "BTTS"}
        outcome_labels = {
            "home": f"Victoire {home_team}", "draw": "Match nul",
            "away": f"Victoire {away_team}", "over": "Over 2.5",
            "under": "Under 2.5", "yes": "BTTS Oui", "no": "BTTS Non",
        }

        msg = (
            f"💵 <b>PARI RÉEL À PLACER</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"⚽ <b>{home_team} vs {away_team}</b>\n"
            f"🏆 {league}\n"
            f"📊 {market_labels.get(market, market)} → <b>{outcome_labels.get(outcome, outcome)}</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"🎯 Cote cible : <b>{odd:.2f}</b>\n"
            f"📈 Edge : <b>{edge:.1%}</b>\n"
            f"💰 Mise recommandée : <b>{stake:,.0f} CFA</b>\n"
            f"🏦 Bankroll réelle : {bankroll_reel:,.0f} CFA\n\n"
            f"▶️ Place ce pari sur ton bookmaker\n"
            f"puis confirme sur le dashboard."
        )
        return await self._send(msg)

    async def notify_retrain_complete(self, model_version: str, n_matches: int) -> bool:
        """Notification après ré-entraînement hebdomadaire."""
        msg = (
            f"🤖 <b>Modèle ré-entraîné</b>\n"
            f"Version : {model_version}\n"
            f"Données : {n_matches} matchs"
        )
        return await self._send(msg, disable_notification=True)

    async def notify_quota_warning(self, remaining: int) -> bool:
        """Alerte si le quota API est presque épuisé."""
        msg = (
            f"⚠️ <b>Quota API-Football faible</b>\n"
            f"Il reste seulement {remaining} requêtes aujourd'hui."
        )
        return await self._send(msg)
