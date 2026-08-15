export type AssetClass = 'CN_STOCK' | 'CRYPTO';

export type FusionPolicy =
  | 'WEIGHT'
  | 'PRIORITY'
  | 'VOTE'
  | 'SAME_DIRECTION_SUM'
  | 'CONFLICT_DROP';

export type BookMember = {
  strategyPublicId: string;
  name: string | null;
  sortOrder: number;
  weight: string;
};

export type BookDetail = {
  publicId: string;
  name: string;
  assetClass: AssetClass;
  fusionPolicy: FusionPolicy | string;
  members: BookMember[];
  createdAt: string;
  updatedAt: string;
};

export type CreateBookBody = {
  name: string;
  assetClass: AssetClass;
  fusionPolicy: FusionPolicy;
  members: { strategyPublicId: string; sortOrder: number; weight: string }[];
};

export type ReplaceMembersBody = {
  members: { strategyPublicId: string; sortOrder: number; weight: string }[];
};
