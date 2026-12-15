#!/usr/bin/env bash
# Equip-MES 生产环境一键自动灾备脚本（MySQL 全量备份 + 图纸 uploads 目录归档，保留最近 14 天）
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/data/backups}"
UPLOAD_DIR="${UPLOAD_DIR:-/data/uploads}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
STAMP=$(date +"%Y%m%d_%H%M%S")

mkdir -p "$BACKUP_DIR"

echo "[$STAMP] 开始备份 MySQL 数据库..."
docker compose exec -T db mysqldump -uprodsync -p"${MYSQL_PASSWORD}" prodsync | gzip > "$BACKUP_DIR/prodsync_${STAMP}.sql.gz"

echo "[$STAMP] 开始归档受控图纸目录..."
if [ -d "$UPLOAD_DIR" ]; then
  tar -czf "$BACKUP_DIR/uploads_${STAMP}.tar.gz" -C "$(dirname "$UPLOAD_DIR")" "$(basename "$UPLOAD_DIR")"
fi

echo "[$STAMP] 清理超过 ${RETENTION_DAYS} 天的历史备份..."
find "$BACKUP_DIR" -type f -mtime +"$RETENTION_DAYS" -delete

echo "[$STAMP] 备份完成：$BACKUP_DIR"
