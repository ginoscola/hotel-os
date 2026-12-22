#!/bin/bash
set -euo pipefail

# ── Configurazione ──────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="$SCRIPT_DIR/../backend/.env"

# Legge DB_NAME e DB_USER da backend/.env. DB_USER si ferma al primo tra ':' (password), '@' (host)
# o '/' — gestisce sia "user@host/db" (nessuna password, il caso reale) sia "user:pass@host/db":
# la vecchia regex si fermava solo al ':' e, senza password, catturava "user@host" per intero,
# causando "role \"ginoscola@localhost\" does not exist" (bug reale, presente dal commit iniziale
# del sistema di backup: pg_dump falliva ogni notte, mai un backup riuscito). Stessa logica già
# corretta in backup.py (_leggi_db_config), da cui questa regex era divergente.
DB_URL_LINE=$(grep '^DATABASE_URL' "$ENV_FILE")
DB_NAME=$(echo "$DB_URL_LINE" | sed 's/.*\/\([^?]*\).*/\1/')
DB_USER=$(echo "$DB_URL_LINE" | sed -E 's#.*://([^:@/]+).*#\1#')
# Host e password: assenti sul Mac (auth locale via peer, "user@host/db"), presenti sul server
# Linux (auth via password, "user:pass@host/db" — vedi migrazione settembre 2026). DB_PASSWORD
# resta vuota se il pattern "user:pass@" non c'è, PGPASSWORD vuota è innocua per pg_dump.
DB_HOST=$(echo "$DB_URL_LINE" | sed -E 's#.*@([^:/]+).*#\1#')
DB_PASSWORD=$(echo "$DB_URL_LINE" | sed -nE 's#.*://[^:@/]+:([^@]+)@.*#\1#p')
if [ -n "$DB_PASSWORD" ]; then
  export PGPASSWORD="$DB_PASSWORD"
fi

# pg_dump: path assoluto per non dipendere dal PATH minimale di launchd/systemd — cercato invece
# di hardcoded, per restare portabile tra macOS (Homebrew, Intel o Apple Silicon) e Linux
# (migrazione settembre 2026, dove pg_dump è semplicemente /usr/bin/pg_dump).
PG_DUMP_BIN=$(command -v pg_dump || true)
if [ -z "$PG_DUMP_BIN" ]; then
  for candidate in /opt/homebrew/bin/pg_dump /usr/local/bin/pg_dump /usr/bin/pg_dump; do
    if [ -x "$candidate" ]; then PG_DUMP_BIN="$candidate"; break; fi
  done
fi
if [ -z "$PG_DUMP_BIN" ]; then
  echo "pg_dump non trovato" >&2
  exit 1
fi

BACKUP_BASE="$HOME/hotelos-backups"
BACKUP_DB="$BACKUP_BASE/db"
BACKUP_LOG="$BACKUP_BASE/logs/backup_log.jsonl"
RASPBERRY_HOST="192.168.100.149"
RASPBERRY_USER="ginoscola"
RASPBERRY_DIR="~/hotelos-backups"
GITHUB_BACKUP_DIR="$BACKUP_BASE/github-repo"
GITHUB_REPO="git@github.com:ginoscola/hotelos-backup.git"
RETENTION_LOCALE=7
RETENTION_RASPBERRY=7
RETENTION_GITHUB=3
# File caricati (originali degli import): fuori dal progetto, condivisi con HotelOS v5 (deploy-sviluppo.md)
UPLOADS_DIR="${HOTELOS_UPLOADS_DIR:-/srv/progetti/hotelos-dati/uploads}"

DATE=$(date +%Y%m%d_%H%M%S)
DUMP_FILE="$BACKUP_DB/hotelos_$DATE.dump"
START_TIME=$(date +%s)

RASPBERRY_OK=false
UPLOADS_OK=false
GITHUB_OK=false
ELIMINATI=0

# ── Funzione log ────────────────────────────────
log_result() {
  local esito=$1
  local errore=${2:-""}
  local end_time
  end_time=$(date +%s)
  local durata=$((end_time - START_TIME))
  local dump_size=0

  [ -f "$DUMP_FILE" ] && dump_size=$(du -m "$DUMP_FILE" | cut -f1)

  printf '{"timestamp":"%s","esito":"%s","dump_file":"%s","dump_size_mb":%s,"raspberry_ok":%s,"uploads_ok":%s,"github_ok":%s,"retention_eliminati":%s,"errore":"%s","durata_secondi":%s}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    "$esito" \
    "$(basename "$DUMP_FILE")" \
    "$dump_size" \
    "$RASPBERRY_OK" \
    "$UPLOADS_OK" \
    "$GITHUB_OK" \
    "$ELIMINATI" \
    "$errore" \
    "$durata" >> "$BACKUP_LOG"
}

# ── 1. Crea cartelle ────────────────────────────
mkdir -p "$BACKUP_DB" "$BACKUP_BASE/logs"

# ── 2. Dump PostgreSQL ──────────────────────────
echo "[$(date)] Avvio dump PostgreSQL..."
if ! "$PG_DUMP_BIN" -h "$DB_HOST" -U "$DB_USER" -d "$DB_NAME" -F c -f "$DUMP_FILE"; then
  log_result "error" "pg_dump fallito"
  exit 1
fi
echo "[$(date)] Dump completato: $(du -h "$DUMP_FILE")"

# ── 3. Copia su Raspberry Pi ────────────────────
echo "[$(date)] Copia su Raspberry Pi..."
if rsync -az --timeout=30 "$DUMP_FILE" "$RASPBERRY_USER@$RASPBERRY_HOST:$RASPBERRY_DIR/db/"; then
  RASPBERRY_OK=true
  echo "[$(date)] Raspberry Pi: OK"
  # Retention sul Raspberry
  ssh "$RASPBERRY_USER@$RASPBERRY_HOST" \
    "ls -t $RASPBERRY_DIR/db/*.dump 2>/dev/null | tail -n +\$((${RETENTION_RASPBERRY}+1)) | xargs -r rm -f" || true
else
  echo "[$(date)] WARNING: Raspberry Pi non raggiungibile"
fi

# ── 3b. File caricati su Raspberry Pi ───────────
# Accumulo, non specchio: senza --delete un file cancellato sul server resta sul Raspberry.
# Dopo la prima copia passano solo i file nuovi o cambiati. Escluse le anteprime temporanee.
if [ -d "$UPLOADS_DIR" ]; then
  echo "[$(date)] Copia file caricati su Raspberry Pi..."
  if rsync -a --timeout=60 --exclude='_anteprima/' "$UPLOADS_DIR/" \
       "$RASPBERRY_USER@$RASPBERRY_HOST:$RASPBERRY_DIR/uploads/"; then
    UPLOADS_OK=true
    echo "[$(date)] File caricati: OK"
  else
    echo "[$(date)] WARNING: copia dei file caricati non riuscita"
  fi
else
  echo "[$(date)] WARNING: cartella file caricati non trovata ($UPLOADS_DIR)"
fi

# ── 4. Push su GitHub ───────────────────────────
echo "[$(date)] Push su GitHub..."

if [ ! -d "$GITHUB_BACKUP_DIR/.git" ]; then
  mkdir -p "$GITHUB_BACKUP_DIR"
  (
    cd "$GITHUB_BACKUP_DIR"
    git init -b main
    git remote add origin "$GITHUB_REPO"
  )
fi

(
  cd "$GITHUB_BACKUP_DIR"

  cp "$DUMP_FILE" "$GITHUB_BACKUP_DIR/"

  # Mantieni solo gli ultimi N dump nel repo
  ls -t "$GITHUB_BACKUP_DIR"/*.dump 2>/dev/null | tail -n +$((RETENTION_GITHUB+1)) | xargs -r rm -f

  cat > "$GITHUB_BACKUP_DIR/README.md" << EOF
# HotelOS Backup

Ultimo backup: $(date '+%d/%m/%Y %H:%M')
File presenti: $(ls -1 *.dump 2>/dev/null | wc -l | tr -d ' ')
EOF

  git add -A
  git commit -m "backup $DATE" --allow-empty -q
)

if (cd "$GITHUB_BACKUP_DIR" && git push origin main --force -q); then
  GITHUB_OK=true
  echo "[$(date)] GitHub: OK"
else
  echo "[$(date)] WARNING: GitHub push fallito"
fi

# ── 5. Retention locale ─────────────────────────
echo "[$(date)] Pulizia backup locali..."
ELIMINATI=$(ls -t "$BACKUP_DB"/*.dump 2>/dev/null | tail -n +$((RETENTION_LOCALE+1)) | wc -l | tr -d ' ')
ls -t "$BACKUP_DB"/*.dump 2>/dev/null | tail -n +$((RETENTION_LOCALE+1)) | xargs -r rm -f

# ── 6. Log finale ───────────────────────────────
if $RASPBERRY_OK && $GITHUB_OK; then
  log_result "success"
elif [ -f "$DUMP_FILE" ]; then
  log_result "partial" "Backup locale OK ma alcune copie remote fallite"
else
  log_result "error" "Dump non completato"
fi

echo "[$(date)] Backup completato."
