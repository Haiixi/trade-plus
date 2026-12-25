-- V42: 企业微信渠道下线（需求 §15.7 R3 / §15.8）
-- 只停用不删除：应用层已拒绝新增/修改 WECOM_GROUP（400「企业微信已下线」），
-- 存量行投递时被安全忽略（不计失败）；物理删除由运维脚本
-- scripts/retire_wecom_alert_channels.sh 在导出备份后执行。
-- ck_alert_channel_kind 保持五类不变：收窄约束会在校验存量行时导致迁移失败（见 2992f3a），
-- 停用后的存量行仍需满足 CHECK 才能合法存在。

-- 幂等：只更新仍是启用状态的行，重复执行为 0 行更新
UPDATE alert_channels SET enabled = FALSE, updated_at = NOW()
WHERE kind = 'WECOM_GROUP' AND enabled = TRUE;
