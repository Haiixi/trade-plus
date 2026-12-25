import { apiFetch } from '../../shared/http';
import type { BookDetail, CreateBookBody, ReplaceMembersBody, UpdateBookBody } from './types';

export async function fetchBooks(): Promise<BookDetail[]> {
  const res = await apiFetch<{ items: BookDetail[] }>('/api/v1/strategy-books');
  return res.items;
}

export async function createBook(body: CreateBookBody): Promise<BookDetail> {
  return apiFetch('/api/v1/strategy-books', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function updateBook(publicId: string, body: UpdateBookBody): Promise<BookDetail> {
  return apiFetch(`/api/v1/strategy-books/${encodeURIComponent(publicId)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function replaceBookMembers(
  publicId: string,
  body: ReplaceMembersBody,
): Promise<BookDetail> {
  return apiFetch(`/api/v1/strategy-books/${encodeURIComponent(publicId)}/members`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export async function deleteBook(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/strategy-books/${encodeURIComponent(publicId)}`, {
    method: 'DELETE',
  });
}

/** 从组合中单独移除一个成员策略：DELETE /api/v1/strategy-books/{publicId}/members/{strategyPublicId}。 */
export async function removeBookMember(
  bookPublicId: string,
  strategyPublicId: string,
): Promise<void> {
  await apiFetch(
    `/api/v1/strategy-books/${encodeURIComponent(bookPublicId)}/members/${encodeURIComponent(strategyPublicId)}`,
    {
      method: 'DELETE',
    },
  );
}

export type BookSignal = {
  instrumentId: string;
  interval: string;
  side: string;
  strength: string | null;
  barTime: string;
  payload: Record<string, unknown> | null;
  runnerId: string | null;
  createdAt: string;
};

export async function fetchBookSignals(
  publicId: string,
  limit = 30,
): Promise<BookSignal[]> {
  const res = await apiFetch<{ items: BookSignal[] }>(
    `/api/v1/strategy-books/${encodeURIComponent(publicId)}/signals?limit=${limit}`,
  );
  return res.items;
}
