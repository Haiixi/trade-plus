import { apiFetch } from '../../shared/http';
import type { CustomIndicator, CustomIndicatorValidateResult } from './types';

export async function fetchCustomIndicators(): Promise<CustomIndicator[]> {
  return apiFetch('/api/v1/custom-indicators');
}

export async function createCustomIndicator(body: {
  name: string;
  description?: string;
  sourceText: string;
}): Promise<CustomIndicator> {
  return apiFetch('/api/v1/custom-indicators', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function updateCustomIndicator(
  publicId: string,
  body: { name?: string; description?: string; sourceText?: string },
): Promise<CustomIndicator> {
  return apiFetch(`/api/v1/custom-indicators/${encodeURIComponent(publicId)}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export async function deleteCustomIndicator(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/custom-indicators/${encodeURIComponent(publicId)}`, {
    method: 'DELETE',
  });
}

/** 编辑器试跑（不落库）。 */
export async function validateCustomIndicator(
  sourceText: string,
): Promise<CustomIndicatorValidateResult> {
  return apiFetch('/api/v1/custom-indicators/validate', {
    method: 'POST',
    body: JSON.stringify({ sourceText }),
  });
}
