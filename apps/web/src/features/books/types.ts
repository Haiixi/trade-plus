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

export type ExecutionMode = 'PAPER' | 'LIVE';

export type BookDetail = {
  publicId: string;
  name: string;
  assetClass: AssetClass;
  fusionPolicy: FusionPolicy | string;
  members: BookMember[];
  executionEnabled: boolean;
  accountPublicId: string | null;
  executionMode: ExecutionMode | string;
  connectionPublicId: string | null;
  createdAt: string;
  updatedAt: string;
};

export type UpdateBookBody = {
  name?: string;
  fusionPolicy?: FusionPolicy;
  executionEnabled?: boolean;
  accountPublicId?: string | null;
  executionMode?: ExecutionMode;
  connectionPublicId?: string | null;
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
