export type User = {
  publicId: string;
  email: string;
  role: string;
  status: string;
};

export type TokenResponse = {
  accessToken: string;
  refreshToken: string;
  tokenType: string;
  expiresIn: number;
  user: User;
};
