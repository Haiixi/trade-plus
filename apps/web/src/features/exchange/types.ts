export type Venue = 'BINANCE' | 'OKX' | 'OKX_DEMO';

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
