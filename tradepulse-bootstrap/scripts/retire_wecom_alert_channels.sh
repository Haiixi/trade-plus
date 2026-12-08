#!/usr/bin/env bash
# 企业微信提醒渠道下线收尾：导出存量 WECOM_GROUP 渠道 → 单事务删除（幂等）。
# 前置：Flyway V42 已把存量 WECOM_GROUP 行停用（enabled=false）；本脚本做物理删除。
# 用法：
#   ./retire_wecom_alert_channels.sh <导出目录> [psql 连接参数...]
# 示例：
#   ./retire_wecom_alert_channels.sh /var/backups/alert-wecom -d tradepulse -U postgres
#   DATABASE_URL=postgres://... ./retire_wecom_alert_channels.sh /var/backups/alert-wecom
# 步骤：
#   1) 客户端 \copy 把 kind='WECOM_GROUP' 的行导出为 CSV（文件名带时间戳，含表头）
#   2) 导出失败 / 文件不可读 / 行数与库内不一致 → 拒绝删除，非 0 退出
#   3) 导出成功后在单个事务里删除这些行
# 幂等：可重复执行；没有 WECOM_GROUP 行时导出仅含表头，删除 0 行。
# 注意：不要顺带清理 alert_rules.channel_public_ids 里悬空的渠道 id——
#   悬空 id 会被应用层安全忽略（findByPublicId 的 ifPresent 静默跳过）；
#   若把规则里的 id 清掉，「仅发企微」的规则会变成空列表，而空列表的语义是
#   「发往该用户全部启用渠道」，反而扩大发送范围。
set -euo pipefail

usage() {
  echo "用法: $0 <导出目录> [psql 连接参数...]" >&2
  echo "示例: $0 /var/backups/alert-wecom -d tradepulse -U postgres" >&2
  exit 2
}

EXPORT_DIR="${1:-}"
[ -n "$EXPORT_DIR" ] || usage
shift

command -v psql >/dev/null 2>&1 || { echo "FAIL: 缺少 psql 命令" >&2; exit 1; }

# 导出含渠道配置：目录与文件仅限执行用户读写（umask 077）
umask 077
mkdir -p "$EXPORT_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
CSV="$EXPORT_DIR/wecom_alert_channels-$STAMP.csv"
# 同一秒内重复执行时换名，绝不覆盖已有的导出（后来的空导出会冲掉先前含数据的导出）
if [ -e "$CSV" ] || [ -e "$CSV.part" ]; then
  CSV="$EXPORT_DIR/wecom_alert_channels-$STAMP-$$.csv"
fi
TMP_CSV="$CSV.part"

# 1) 导出存量企微渠道的全列（含 config），保证导出可用于恢复。
#    \copy 走客户端进程，导出文件归执行用户所有。
psql "$@" -v ON_ERROR_STOP=1 -c \
  "\copy (SELECT * FROM alert_channels WHERE kind = 'WECOM_GROUP' ORDER BY id) TO '$TMP_CSV' WITH (FORMAT csv, HEADER true)"

# 2) 导出完整性检查：文件存在、可读、非空，且数据行数与库内一致；任一不满足拒绝删除
if [ ! -f "$TMP_CSV" ] || [ ! -r "$TMP_CSV" ] || [ ! -s "$TMP_CSV" ]; then
  echo "FAIL: 导出文件缺失 / 不可读 / 为空：$TMP_CSV，拒绝删除" >&2
  exit 1
fi
DB_COUNT="$(psql "$@" -v ON_ERROR_STOP=1 -At -c "SELECT count(*) FROM alert_channels WHERE kind = 'WECOM_GROUP'")"
CSV_COUNT="$(tail -n +2 "$TMP_CSV" | grep -c . || true)"
if [ "$DB_COUNT" != "$CSV_COUNT" ]; then
  echo "FAIL: 行数不一致（库内 $DB_COUNT / 导出 $CSV_COUNT），拒绝删除" >&2
  exit 1
fi
mv "$TMP_CSV" "$CSV"

# 3) 单事务删除（-1 保证全部成功或全部回滚）
DELETED="$(psql "$@" -v ON_ERROR_STOP=1 -1 -At -c \
  "WITH del AS (DELETE FROM alert_channels WHERE kind = 'WECOM_GROUP' RETURNING 1) SELECT count(*) FROM del")"

echo "DONE: 导出 $CSV_COUNT 行 → $CSV，删除 $DELETED 行"
