// DEEPCOIN（深币）：支持签名只读校验（真实执行仅支持 MAINNET 连接，无测试网）。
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
  /** 最近一次校验失败原因码（INVALID_API_KEY / NETWORK_UNREACHABLE 等）；旧后端不返回。 */
  statusReason?: string | null;
  /** 校验接口响应：是否校验通过；旧后端不返回。 */
  verified?: boolean | null;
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
