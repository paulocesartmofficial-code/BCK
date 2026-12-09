#!/usr/bin/env bash
# Restaura um backup do BCK Finance.
# Uso: sudo ./scripts/restore.sh <arquivo .tar.age ou .tar> <arquivo-da-chave-privada-age>
# Antes de restaurar, faz um backup de segurança do estado atual.
source "$(dirname "$0")/lib.sh"
exigir_env

ARQ="${1:-}"; CHAVE="${2:-}"
if [[ -z "$ARQ" || ! -f "$ARQ" ]]; then
  vermelho "Uso: sudo ./scripts/restore.sh <backup.tar.age> <chave-privada.txt>"
  echo "Backups locais disponíveis:"; ls -1t "$DEPLOY"/backups/*/bck-* 2>/dev/null | grep -v sha256 | head -20
  exit 1
fi
ARQ="$(readlink -f "$ARQ")"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

titulo "1/6 Conferindo integridade"
if [[ -f "$ARQ.sha256" ]]; then
  (cd "$(dirname "$ARQ")" && sha256sum -c "$(basename "$ARQ").sha256") || { vermelho "SHA-256 não confere: arquivo corrompido"; exit 1; }
else
  amarelo "Sem arquivo .sha256 ao lado do backup — integridade conferida só pelo manifesto interno."
fi

titulo "2/6 Descriptografando"
if [[ "$ARQ" == *.age ]]; then
  [[ -f "$CHAVE" ]] || { vermelho "Informe o arquivo da chave privada age (2º argumento)."; exit 1; }
  age -d -i "$CHAVE" -o "$TMP/bundle.tar" "$ARQ"
else
  cp "$ARQ" "$TMP/bundle.tar"
fi
tar -xf "$TMP/bundle.tar" -C "$TMP"
for f in manifest.json database.dump files.tar.gz; do [[ -f "$TMP/$f" ]] || { vermelho "Pacote inválido: falta $f"; exit 1; }; done
python3 - "$TMP" <<'PY'
import hashlib, json, sys, pathlib
d = pathlib.Path(sys.argv[1]); m = json.loads((d / "manifest.json").read_text())
for f, k in (("database.dump", "database_dump_sha256"), ("files.tar.gz", "files_tar_sha256")):
    h = hashlib.sha256((d / f).read_bytes()).hexdigest()
    if h != m[k]:
        sys.exit(f"hash de {f} não confere com o manifesto")
print(f"Backup de {m['created_at']} ({m['kind']}). Registros: " + ", ".join(f"{k}={v}" for k, v in m["table_counts"].items()))
PY

echo
amarelo "ATENÇÃO: isto SUBSTITUI todos os dados atuais pelos dados do backup."
read -rp "Digite RESTAURAR para continuar: " OK
[[ "$OK" == "RESTAURAR" ]] || { echo "Cancelado."; exit 1; }

titulo "3/6 Backup de segurança do estado atual"
"${COMPOSE[@]}" up -d >/dev/null 2>&1 && aguardar_saude bck-api 240
"${COMPOSE[@]}" exec -T bck-backup python -m app.backup_service once pre_update || {
  amarelo "Não foi possível fazer o backup de segurança."; read -rp "Continuar mesmo assim? (digite SIM): " S; [[ "$S" == "SIM" ]] || exit 1; }

titulo "4/6 Parando API e worker (banco continua no ar)"
# se algo falhar daqui em diante, os serviços são religados para o sistema não ficar fora do ar
trap 'vermelho "Falha na restauração. Religando serviços (dados podem estar parcialmente restaurados; o backup de segurança está em deploy/backups/pre_update)."; "${COMPOSE[@]}" up -d; rm -rf "$TMP"' ERR
"${COMPOSE[@]}" stop bck-api bck-worker bck-backup bck-proxy

titulo "5/6 Restaurando banco e arquivos"
DB=$(env_valor POSTGRES_DB); U=$(env_valor POSTGRES_USER)
"${COMPOSE[@]}" exec -T bck-database psql -U "$U" -d postgres -v ON_ERROR_STOP=1 -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='$DB' AND pid<>pg_backend_pid();" >/dev/null
"${COMPOSE[@]}" exec -T bck-database dropdb -U "$U" --if-exists "$DB"
"${COMPOSE[@]}" exec -T bck-database createdb -U "$U" "$DB"
"${COMPOSE[@]}" exec -T bck-database pg_restore -U "$U" -d "$DB" --no-owner --no-privileges --exit-on-error < "$TMP/database.dump"
# arquivos: limpa e extrai no volume de dados usando um container descartável (usuário 10001)
chown -R 10001:10001 "$TMP"
"${COMPOSE[@]}" run --rm --no-deps -T -v "$TMP:/restore:ro" --entrypoint sh bck-worker -c \
  'rm -rf /data/documents /data/imports && tar -xzf /restore/files.tar.gz -C /data && echo "arquivos restaurados: $(find /data -type f | wc -l)"'

titulo "6/6 Subindo serviços e conferindo"
"${COMPOSE[@]}" up -d
aguardar_saude bck-api 240
python3 - "$TMP" <<'PY' > "$TMP/expected.txt"
import json, sys, pathlib
m = json.loads((pathlib.Path(sys.argv[1]) / "manifest.json").read_text())
for k, v in m["table_counts"].items(): print(k, v)
PY
ERRO=0
while read -r T N; do
  GOT=$("${COMPOSE[@]}" exec -T bck-database psql -U "$U" -d "$DB" -At -c "SELECT count(*) FROM $T" < /dev/null)
  if [[ "$GOT" == "$N" ]]; then echo "  ok  $T = $GOT"; else vermelho "  DIVERGE $T: esperado $N, obtido $GOT"; ERRO=1; fi
done < "$TMP/expected.txt"
[[ $ERRO -eq 0 ]] && verde "Restauração concluída e conferida." || { vermelho "Restauração com divergências — verifique."; exit 1; }
