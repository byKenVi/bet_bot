# BetBot IA — Guide de déploiement (gratuit, ~15 min)

## Stack gratuite
| Service | Rôle | Coût |
|---------|------|------|
| Render.com | Backend FastAPI + frontend React | 0$ |
| Supabase | PostgreSQL (500 MB) | 0$ |
| UptimeRobot | Keep-alive (évite le sleep Render) | 0$ |
| Telegram Bot | Notifications iPhone | 0$ |
| API-Football | Données matchs (100 req/jour) | 0$ |

---

## Étape 1 — PostgreSQL sur Supabase (3 min)

1. Aller sur **https://supabase.com** → Sign up (GitHub ou email)
2. Cliquer **New project** → choisir un nom et un mot de passe fort
3. Région : choisir **EU West** (plus proche)
4. Attendre 1 min que le projet démarre
5. Aller dans **Settings → Database → Connection string → URI**
6. Copier l'URL (format `postgresql://postgres:[MOT_DE_PASSE]@db.xxx.supabase.co:5432/postgres`)
7. **Remplacer `[YOUR-PASSWORD]`** par le mot de passe saisi à l'étape 2

> Garde cette URL : c'est ta `DATABASE_URL`

---

## Étape 2 — Telegram Bot (2 min)

1. Ouvrir Telegram → chercher `@BotFather`
2. Envoyer `/newbot` → donner un nom (ex: BetBot Kevin) → un username (ex: betbotkevin_bot)
3. Copier le **token** (format `7123456789:AAF-abcde...`)
8545199174:AAESZrf29_Z2yUolnAF8Pe2AR9NMh7qyh6M
4. Chercher `@userinfobot` → envoyer `/start` → copier ton **id** (nombre entier, ex: `987654321`)
5955515899

---

## Étape 3 — API-Football (1 min)

1. Aller sur **https://dashboard.api-football.com/register**
2. Créer un compte gratuit
3. Copier la **API Key** dans le dashboard

---

## Étape 4 — Déployer sur Render (5 min)

### 4a. Pousser le code sur GitHub

```bash
# Dans e:\Bot_IA\Bet_bot
git init
git add .
git commit -m "BetBot IA initial"

# Créer un repo sur github.com (bouton + → New repository)
# Nommer "betbot-ia", laisser privé, NE PAS initialiser avec README
# Puis :
git remote add origin https://github.com/TON_USERNAME/betbot-ia.git
git branch -M main
git push -u origin main
```

### 4b. Créer le service Render

1. Aller sur **https://render.com** → Sign up (avec GitHub)
2. Cliquer **New +** → **Web Service**
3. Connecter ton repo GitHub `betbot-ia`
4. Render détecte automatiquement le `render.yaml` → cliquer **Apply**
5. Si non détecté, configurer manuellement :
   - **Build Command** : `pip install -r requirements.txt && cd frontend && npm ci && npm run build && cd ..`
   - **Start Command** : `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
   - **Plan** : Free

### 4c. Variables d'environnement sur Render

Dans ton service Render → **Environment** → ajouter :

```
DATABASE_URL       = postgresql://postgres:MOT_DE_PASSE@db.xxx.supabase.co:5432/postgres
API_FOOTBALL_KEY   = ta_clé_api_football
TELEGRAM_TOKEN     = 7123456789:AAF-abcde...
TELEGRAM_CHAT_ID   = 987654321
MODE               = fictif
```

→ Cliquer **Save Changes** → le service redémarre automatiquement

---

## Étape 5 — Empêcher le sleep Render (2 min)

Le plan gratuit Render met le service en veille après 15 min sans requête.
UptimeRobot le maintient éveillé avec un ping toutes les 5 min (gratuit).

1. Aller sur **https://uptimerobot.com** → Sign up gratuit
2. **Add New Monitor** :
   - Type : **HTTP(s)**
   - Friendly Name : BetBot IA
   - URL : `https://ton-service.onrender.com/api/health`
   - Monitoring Interval : **5 minutes**
3. Cliquer **Create Monitor**

> Ton URL Render ressemble à `https://betbot-ia.onrender.com`

---

## Étape 6 — Installer la PWA sur iPhone (1 min)

1. Ouvrir **Safari** sur iPhone (pas Chrome, pas Firefox — Safari uniquement)
2. Aller sur `https://ton-service.onrender.com`
3. Appuyer sur le bouton **Partager** (carré avec flèche vers le haut)
4. Sélectionner **Sur l'écran d'accueil**
5. Nommer "BetBot IA" → **Ajouter**

---

## Vérification

```bash
# L'API répond ?
curl https://ton-service.onrender.com/api/health

# Test notification Telegram
curl https://ton-service.onrender.com/api/notifications/test
```

Réponses attendues :
```json
{"status": "ok", "quota_remaining": 95}
{"sent": true}
```

Si `"sent": true` → un message Telegram doit arriver sur ton téléphone.

---

## Développement local

```bash
# Backend
pip install -r requirements.txt

# Créer un fichier .env à la racine
DATABASE_URL=postgresql://postgres:MOT_DE_PASSE@db.xxx.supabase.co:5432/postgres
API_FOOTBALL_KEY=ta_clé
TELEGRAM_TOKEN=ton_token
TELEGRAM_CHAT_ID=ton_chat_id
MODE=fictif

# Lancer (Windows PowerShell)
$env:DATABASE_URL="postgresql://..."
$env:API_FOOTBALL_KEY="..."
$env:TELEGRAM_TOKEN="..."
$env:TELEGRAM_CHAT_ID="..."
uvicorn backend.main:app --reload --port 8000

# Frontend (autre terminal)
cd frontend
npm install
npm start
# → http://localhost:3000
```

---

## Architecture des tâches automatiques

| Tâche | Heure | Description |
|-------|-------|-------------|
| Analyse quotidienne | 10h00 UTC | Scrape matchs + calcule paris + notifications |
| Sync scores live | Toutes les 10 min | Met à jour matchs en cours |
| Règlement paris | Toutes les heures | Clôture paris des matchs terminés |
| Résumé quotidien | 22h00 UTC | Notification bilan Telegram |
| Re-entraînement | Dimanche 23h00 UTC | Ré-entraîne XGBoost + Poisson |
| Entraînement initial | Au 1er démarrage | Télécharge historique 2024/2025 (5 req API) |

---

## FAQ

**Le premier démarrage prend longtemps ?**
→ Normal. Render installe les dépendances Python + compile le frontend React (~3-5 min).

**Pas de paris recommandés ?**
→ Normal si edge < 7%. Le modèle s'entraîne d'abord au démarrage (5 requêtes API).
→ Attendre le lendemain à 10h UTC pour la première analyse complète.

**"Application Error" sur Render ?**
→ Vérifier les logs : Render dashboard → ton service → **Logs**
→ Cause la plus fréquente : `DATABASE_URL` mal copiée (remplacer `[YOUR-PASSWORD]`)

**Comment vérifier que Supabase est bien connecté ?**
→ Render logs → chercher "Démarrage du système..." sans erreur SQLAlchemy

**Le service dort malgré UptimeRobot ?**
→ Vérifier que l'URL dans UptimeRobot est exactement `/api/health` (pas `/`)

---

## Coûts réels

Tout est gratuit tant que :
- Base de données < 500 MB (largement suffisant pour des années)
- Moins de 750h/mois de runtime Render (= 1 service en continu)
- Moins de 100 requêtes/jour API-Football
