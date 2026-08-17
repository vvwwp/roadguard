import type {
  EvidenceCollection,
  Metric,
  Page,
  RunDetail,
  RunSummary
} from "./types";

interface PagedItems<T> {
  items: T[];
  page: Page;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { Accept: "application/json", ...(init?.headers ?? {}) }
  });
  if (!response.ok) {
    let message = response.statusText;
    let code = "request_failed";
    try {
      const body = (await response.json()) as { error?: { code?: string; message?: string } };
      code = body.error?.code ?? code;
      message = body.error?.message ?? message;
    } catch {
      // The status text is enough when a proxy returns a non-JSON error.
    }
    throw new ApiError(response.status, code, message);
  }
  return (await response.json()) as T;
}

export async function listRuns(status?: string): Promise<RunSummary[]> {
  const params = new URLSearchParams({ limit: "1000" });
  if (status) params.set("status", status);
  const page = await request<PagedItems<RunSummary>>(`/api/runs?${params.toString()}`);
  return page.items;
}

export async function getRun(id: string): Promise<RunDetail> {
  return request<RunDetail>(`/api/runs/${encodeURIComponent(id)}`);
}

async function getEvidencePage(
  path: string,
  params: URLSearchParams,
  offset: number
): Promise<EvidenceCollection> {
  params.set("limit", "1000");
  params.set("offset", String(offset));
  return request<EvidenceCollection>(`${path}?${params.toString()}`);
}

export async function getAllEvidence(
  path: string,
  params: URLSearchParams = new URLSearchParams()
): Promise<EvidenceCollection> {
  const features: EvidenceCollection["features"] = [];
  let offset = 0;
  let page: Page = { limit: 1000, offset: 0, total: 0, next_offset: null };
  do {
    const response = await getEvidencePage(path, new URLSearchParams(params), offset);
    features.push(...response.features);
    page = response.page;
    offset = page.next_offset ?? page.total;
  } while (page.next_offset !== null);
  return { type: "FeatureCollection", features, page: { ...page, offset: 0, next_offset: null } };
}

export async function getMetrics(id: string): Promise<Metric[]> {
  const response = await request<{ items: Metric[] }>(`/api/runs/${encodeURIComponent(id)}/metrics`);
  return response.items;
}
