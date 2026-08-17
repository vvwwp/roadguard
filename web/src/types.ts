export type GateStatus = "PASS" | "WARN" | "FAIL";

export interface Page {
  limit: number;
  offset: number;
  total: number;
  next_offset: number | null;
}

export interface Area {
  id: string;
  name: string;
  source_crs: string;
  analysis_srid: number;
  bbox: GeoJSON.Geometry;
}

export interface Version {
  id: string;
  area_id: string;
  snapshot_at: string;
  feature_count: number;
  total_length_m: number;
  road_class_counts: Record<string, number>;
  content_sha256: string;
}

export interface RunSummary {
  id: string;
  area_id: string;
  area_name: string;
  status: GateStatus;
  created_at: string;
  validation_run_id: string;
  graph_run_id: string;
  diff_run_id: string | null;
  baseline_version_id: string;
  candidate_version_id: string;
  candidate_snapshot_at: string;
  candidate_feature_count: number;
  finding_count: number;
  triggered_rule_count: number;
}

export interface RunDetail extends RunSummary {
  area: Area;
  baseline: Version;
  candidate: Version;
  gate: Gate;
  validation: StageRun;
  graph: StageRun;
  diff: DiffRun | null;
}

export interface StageRun {
  id: string;
  status?: string;
  issue_count: number;
  summary: Record<string, unknown>;
  diff_run_id: string | null;
}

export interface Gate {
  id: string;
  status: GateStatus;
  created_at: string;
  triggered_rules: Array<Record<string, unknown>>;
  summary: Record<string, unknown>;
}

export interface DiffRun {
  id: string;
  summary: Record<string, unknown>;
  change_count: number;
}

export interface EvidenceFeature {
  type: "Feature";
  id: string;
  geometry: GeoJSON.Geometry | null;
  properties: Record<string, unknown>;
}

export interface EvidenceCollection {
  type: "FeatureCollection";
  features: EvidenceFeature[];
  page: Page;
}

export interface Metric {
  name: string;
  value: number;
  unit: string;
  parameters: Record<string, unknown>;
}
