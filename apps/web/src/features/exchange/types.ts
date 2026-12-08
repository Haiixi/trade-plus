// DEEPCOIN（深币）：后端已接受连接，适配器尚未接入（计划 M6）——前端允许保存，
// 但不支持连通性校验与实盘下单（需求 §15.1 Q6）。
export type Venue = 'BINANCE' | 'OKX' | 'OKX_DEMO' | 'DEEPCOIN';

export type Network = 'TESTNET' | 'MAINNET';

export type ConnectionStatus = 'PENDING' | 'ACTIVE' | 'INVALID' | 'REVOKED';

export type Connection = {
  publicId: string;
  venue: Venue;
  network: Network;
  label: string | null;
  permissions: string;
  status: ConnectionStatus;
  lastVerifiedAt: string | null;
  lastError: string | null;
  createdAt: string;
};

export type CreateConnectionBody = {
  venue: Venue;
  network: Network;
  label?: string | null;
  permissions: string;
  apiKey: string;
  apiSecret: string;
  passphrase?: string | null;
};
