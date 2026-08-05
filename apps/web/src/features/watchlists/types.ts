export type WatchlistGroup = {
  groupId: string;
  name: string;
  sortOrder?: number;
  itemCount?: number;
  isDefault?: boolean;
};

export type WatchlistItem = {
  instrumentId: string;
  assetClass?: string;
  symbol?: string;
  name?: string;
  lastPrice?: string | null;
  changePct?: string | null;
  volume?: string | null;
  asOf?: string | null;
  venue?: string;
};
