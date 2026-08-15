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
