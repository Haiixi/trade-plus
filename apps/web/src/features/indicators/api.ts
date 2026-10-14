import { apiFetch } from '../../shared/http';
import type {
  BuiltinIndicator,
  BuiltinTemplateResponse,
  CustomIndicator,
  CustomIndicatorValidateResult,
  TranspileResult,
} from './types';

/** 基础指标目录（内置 6 个，只读）。 */
export async function fetchBuiltinIndicators(): Promise<BuiltinIndicator[]> {
  return apiFetch('/api/v1/custom-indicators/builtins');
}

/** 基础指标复制模板：按参数覆盖值渲染参数化 Python 源码。 */
export async function fetchBuiltinTemplate(
  key: string,
  params: Record<string, string>,
): Promise<BuiltinTemplateResponse> {
  const sp = new URLSearchParams(params);
  const qs = sp.toString();
  return apiFetch(
    `/api/v1/custom-indicators/builtins/${encodeURIComponent(key)}/template${qs ? `?${qs}` : ''}`,
  );
}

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

/** 方言源码 → 自定义指标 Python 源码（不落库）。 */
export async function transpileIndicator(
  dialect: 'AUTO' | 'PINE_V5',
  sourceText: string,
): Promise<TranspileResult> {
  return apiFetch('/api/v1/custom-indicators/transpile', {
    method: 'POST',
    body: JSON.stringify({ dialect, sourceText }),
  });
}
