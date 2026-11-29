-- M3 飞书自建应用渠道（设计 §3.6）

ALTER TABLE alert_channels DROP CONSTRAINT ck_alert_channel_kind;

ALTER TABLE alert_channels
    ADD CONSTRAINT ck_alert_channel_kind
    CHECK (kind IN ('FEISHU_WEBHOOK', 'FEISHU_APP', 'WECOM_GROUP', 'EMAIL', 'SMS'));

COMMENT ON COLUMN alert_channels.config IS '渠道配置 JSON：自定义机器人 webhookUrl；自建应用 appId/appSecret/chatId';
