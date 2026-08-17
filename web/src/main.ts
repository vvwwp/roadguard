import maplibregl, { type Map, type MapMouseEvent, type StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { ApiError, getAllEvidence, getMetrics, getRun, listRuns } from "./api";
import type { EvidenceCollection, EvidenceFeature, GateStatus, Metric, RunDetail, RunSummary } from "./types";
import "./styles.css";

type View = "overview" | "changes" | "issues" | "impact";

const VIEWS = new Set<View>(["overview", "changes", "issues", "impact"]);
const GATE_STATUSES = new Set<GateStatus>(["PASS", "WARN", "FAIL"]);
const CHANGE_TYPES = new Set([
  "added",
  "removed",
  "geometry_changed",
  "attribute_changed",
  "geometry_and_attribute_changed",
  "split",
  "merge"
]);
const ISSUE_STAGES = new Set(["validation", "graph"]);
const ISSUE_SEVERITIES = new Set(["error", "warning"]);
const initialParams = new URLSearchParams(window.location.search);

function allowedValue<T extends string>(value: string | null, allowed: Set<T>): T | "" {
  return value && allowed.has(value as T) ? (value as T) : "";
}

interface AppState {
  runs: RunSummary[];
  selectedRun: RunDetail | null;
  changes: EvidenceCollection | null;
  changesUnavailable: boolean;
  issues: EvidenceCollection | null;
  metrics: Metric[];
  view: View;
  statusFilter: "" | GateStatus;
  changeType: string;
  issueStage: string;
  issueSeverity: string;
  map: Map | null;
  selectedFeature: EvidenceFeature | null;
  loading: boolean;
  error: string | null;
}

const state: AppState = {
  runs: [],
  selectedRun: null,
  changes: null,
  changesUnavailable: false,
  issues: null,
  metrics: [],
  view: allowedValue(initialParams.get("view"), VIEWS) || "overview",
  statusFilter: allowedValue(initialParams.get("status"), GATE_STATUSES),
  changeType: allowedValue(initialParams.get("change_type"), CHANGE_TYPES),
  issueStage: allowedValue(initialParams.get("stage"), ISSUE_STAGES),
  issueSeverity: allowedValue(initialParams.get("severity"), ISSUE_SEVERITIES),
  map: null,
  selectedFeature: null,
  loading: false,
  error: null
};

const appRoot = document.querySelector<HTMLDivElement>("#app");
if (!appRoot) throw new Error("app root is missing");
const root: HTMLDivElement = appRoot;

function escapeHtml(value: unknown): string {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatDate(value: string | undefined): string {
  if (!value) return "未记录";
  return new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "short"
  }).format(new Date(value));
}

function formatNumber(value: unknown, digits = 0): string {
  const number = Number(value);
  return Number.isFinite(number)
    ? new Intl.NumberFormat("zh-CN", { maximumFractionDigits: digits }).format(number)
    : "-";
}

function statusLabel(status: GateStatus): string {
  return status === "PASS" ? "通过" : status === "WARN" ? "警告" : "阻断";
}

function renderShell(): void {
  root.innerHTML = `
    <div class="app-shell">
      <header class="topbar">
        <div class="brand-lockup">
          <div class="brand-mark">RG</div>
          <div>
            <div class="brand-name">RoadGuard</div>
            <div class="brand-subtitle">道路版本质量证据</div>
          </div>
        </div>
        <div class="topbar-meta"><span class="status-dot"></span><span id="api-status">正在连接 API</span><a href="/docs" target="_blank" rel="noreferrer">API 文档</a></div>
      </header>
      <div class="workspace">
        <aside class="sidebar">
          <div class="sidebar-heading"><div><span class="eyebrow">REVIEW RUNS</span><h1>运行</h1></div><span class="run-count" id="run-count">0</span></div>
          <label class="field-label" for="status-filter">门禁状态</label>
          <select class="select-control" id="status-filter"><option value="">全部状态</option><option value="PASS">通过</option><option value="WARN">警告</option><option value="FAIL">阻断</option></select>
          <div id="run-list" class="run-list" aria-live="polite"></div>
          <div class="sidebar-note"><strong>只读证据空间</strong><span>数据、门禁结论和地图证据来自 PostGIS，当前界面不会修改运行结果。</span></div>
        </aside>
        <main class="main-content">
          <div id="page-status" class="page-status" hidden></div>
          <section id="run-header" class="run-header"></section>
          <nav class="view-tabs" aria-label="证据视图">
            <button class="tab-button active" data-view="overview">总览</button>
            <button class="tab-button" data-view="changes">变化 <span id="changes-count" class="tab-count">0</span></button>
            <button class="tab-button" data-view="issues">问题 <span id="issues-count" class="tab-count">0</span></button>
            <button class="tab-button" data-view="impact">网络影响</button>
          </nav>
          <section class="map-workspace">
            <div class="map-panel">
              <div id="map" class="map-canvas"></div>
              <div class="map-toolbar">
                <button class="tool-button active" id="toggle-changes" type="button">变化图层</button>
                <button class="tool-button active" id="toggle-issues" type="button">问题图层</button>
                <span class="map-hint">点击线条查看证据</span>
              </div>
            </div>
            <aside id="inspector" class="inspector"><div class="inspector-empty">选择地图上的证据线条<br /><span>详情会显示在这里</span></div></aside>
          </section>
          <section id="detail-panel" class="detail-panel"></section>
        </main>
      </div>
    </div>`;

  document.querySelector<HTMLSelectElement>("#status-filter")?.addEventListener("change", async (event) => {
    state.statusFilter = (event.target as HTMLSelectElement).value as AppState["statusFilter"];
    updateUrlState();
    await loadRuns();
  });
  document.querySelectorAll<HTMLButtonElement>("[data-view]").forEach((button) => {
    button.addEventListener("click", async () => {
      state.view = button.dataset.view as View;
      clearInspector();
      await reloadEvidence();
      updateView();
    });
  });
  document.querySelector<HTMLButtonElement>("#toggle-changes")?.addEventListener("click", () => toggleLayer("changes-line", "#toggle-changes"));
  document.querySelector<HTMLButtonElement>("#toggle-issues")?.addEventListener("click", () => toggleLayer("issues-line", "#toggle-issues"));
  const statusSelect = document.querySelector<HTMLSelectElement>("#status-filter");
  if (statusSelect) statusSelect.value = state.statusFilter;
}

function showPageStatus(message: string, kind: "loading" | "error" | "info"): void {
  const element = document.querySelector<HTMLDivElement>("#page-status");
  if (!element) return;
  element.hidden = !message;
  element.className = `page-status ${kind}`;
  element.textContent = message;
}

function clearInspector(): void {
  state.selectedFeature = null;
  const inspector = document.querySelector<HTMLDivElement>("#inspector");
  if (inspector) {
    inspector.innerHTML = `<div class="inspector-empty">选择地图上的证据线条<br /><span>详情会显示在这里</span></div>`;
  }
}

function renderRunList(): void {
  const list = document.querySelector<HTMLDivElement>("#run-list");
  const count = document.querySelector<HTMLSpanElement>("#run-count");
  if (!list || !count) return;
  count.textContent = String(state.runs.length);
  if (state.runs.length === 0) {
    list.innerHTML = `<div class="empty-state">没有匹配的运行</div>`;
    return;
  }
  list.innerHTML = state.runs
    .map((run) => `<button class="run-item ${run.id === state.selectedRun?.id ? "selected" : ""}" data-run-id="${run.id}">
      <span class="status-chip ${run.status.toLowerCase()}">${run.status}</span>
      <span class="run-item-copy"><strong>${escapeHtml(run.area_name)}</strong><small>${escapeHtml(formatDate(run.created_at))}</small></span>
      <span class="run-item-count">${formatNumber(run.finding_count)}<small> 条证据</small></span>
    </button>`)
    .join("");
  list.querySelectorAll<HTMLButtonElement>("[data-run-id]").forEach((button) => {
    button.addEventListener("click", () => void selectRun(button.dataset.runId ?? ""));
  });
}

function renderRunHeader(): void {
  const header = document.querySelector<HTMLDivElement>("#run-header");
  if (!header) return;
  const run = state.selectedRun;
  if (!run) {
    header.innerHTML = `<div class="empty-header"><span class="eyebrow">ROADGUARD</span><h2>选择一个运行开始复核</h2></div>`;
    return;
  }
  header.innerHTML = `<div class="header-main"><div><span class="eyebrow">${escapeHtml(run.area_name)} · 运行 ${escapeHtml(run.id.slice(0, 8))}</span><h2>${escapeHtml(formatDate(run.candidate.snapshot_at))} 候选版本</h2><p>基准 ${escapeHtml(formatDate(run.baseline.snapshot_at))} → 候选 ${escapeHtml(formatDate(run.candidate.snapshot_at))}</p></div><div class="gate-status ${run.gate.status.toLowerCase()}"><span>${run.gate.status}</span><small>${statusLabel(run.gate.status)}</small></div></div>
    <div class="summary-grid"><div class="summary-stat"><span>候选道路</span><strong>${formatNumber(run.candidate.feature_count)}</strong><small>条要素</small></div><div class="summary-stat"><span>变化记录</span><strong id="summary-changes">-</strong><small>条变化</small></div><div class="summary-stat"><span>问题记录</span><strong id="summary-issues">${formatNumber(run.gate.summary.finding_count)}</strong><small>条证据</small></div><div class="summary-stat"><span>触发规则</span><strong>${formatNumber(run.gate.summary.triggered_rule_count)}</strong><small>条门禁规则</small></div></div>`;
}

function renderDetailPanel(): void {
  const panel = document.querySelector<HTMLDivElement>("#detail-panel");
  if (!panel) return;
  const run = state.selectedRun;
  if (!run) {
    panel.innerHTML = "";
    return;
  }
  const changeCount = state.changes?.page.total ?? 0;
  const issueCount = state.issues?.page.total ?? 0;
  document.querySelector("#summary-changes")?.replaceChildren(document.createTextNode(formatNumber(changeCount)));
  document.querySelector("#summary-issues")?.replaceChildren(document.createTextNode(formatNumber(issueCount)));
  document.querySelector("#changes-count")?.replaceChildren(document.createTextNode(formatNumber(changeCount)));
  document.querySelector("#issues-count")?.replaceChildren(document.createTextNode(formatNumber(issueCount)));
  if (state.view === "overview") {
    const triggers = run.gate.triggered_rules.length > 0
      ? run.gate.triggered_rules.map((item) => `<li><span class="rule-code">${escapeHtml(item.rule_id)}</span><span>${escapeHtml(item.action)} · ${escapeHtml(item.stage)}</span><strong>${formatNumber(item.count)}</strong></li>`).join("")
      : `<li class="no-findings"><span>没有触发门禁规则</span><strong>PASS</strong></li>`;
    panel.innerHTML = `<div class="detail-columns"><section class="detail-section"><div class="section-title"><span class="eyebrow">GATE DECISION</span><h3>门禁结论</h3></div><ul class="rule-list">${triggers}</ul></section><section class="detail-section"><div class="section-title"><span class="eyebrow">NETWORK SIGNALS</span><h3>网络影响指标</h3></div><div class="metric-list">${state.metrics.slice(0, 6).map((metric) => `<div class="metric-row"><span>${escapeHtml(metric.name)}</span><strong>${formatNumber(metric.value, 2)} <small>${escapeHtml(metric.unit)}</small></strong></div>`).join("") || `<div class="empty-state">该运行没有网络指标</div>`}</div></section></div>`;
    return;
  }
  const evidence = state.view === "issues" || state.view === "impact" ? state.issues : state.changes;
  const features = evidence?.features ?? [];
  const empty = state.changesUnavailable && state.view === "changes"
    ? "该运行没有一致关联的差异证据"
    : state.view === "impact"
      ? "当前运行没有可展示的网络影响证据"
      : "当前筛选没有证据";
  const results = features.length === 0
    ? `<div class="empty-state">${empty}</div>`
    : `<div class="evidence-table">${features.slice(0, 80).map((feature, index) => renderEvidenceRow(feature, index)).join("")}</div>${features.length > 80 ? `<div class="table-footnote">地图已加载 ${formatNumber(features.length)} 条证据，列表显示前 80 条。</div>` : ""}`;
  panel.innerHTML = `<div class="detail-section full-width"><div class="section-title"><span class="eyebrow">${state.view === "changes" ? "CHANGE EVIDENCE" : "ISSUE EVIDENCE"}</span><h3>${state.view === "impact" ? "受影响路径与高影响编辑" : state.view === "changes" ? "版本变化" : "规则问题"}</h3></div><div class="filter-row">${renderFilters()}</div>${results}</div>`;
  bindFilters();
  panel.querySelectorAll<HTMLButtonElement>("[data-feature-index]").forEach((button) => button.addEventListener("click", () => focusFeature(features[Number(button.dataset.featureIndex)])));
}

function renderFilters(): string {
  if (state.view === "changes") {
    return `<label>变化类型<select id="change-type-filter" class="select-control compact"><option value="">全部变化</option><option value="added">新增</option><option value="removed">删除</option><option value="geometry_changed">几何变化</option><option value="attribute_changed">属性变化</option><option value="geometry_and_attribute_changed">几何与属性</option><option value="split">拆分</option><option value="merge">合并</option></select></label>`;
  }
  if (state.view === "impact") {
    return `<label>严重度<select id="issue-severity-filter" class="select-control compact"><option value="">全部严重度</option><option value="error">错误</option><option value="warning">警告</option></select></label>`;
  }
  return `<label>阶段<select id="issue-stage-filter" class="select-control compact"><option value="">全部阶段</option><option value="validation">静态规则</option><option value="graph">网络影响</option></select></label><label>严重度<select id="issue-severity-filter" class="select-control compact"><option value="">全部严重度</option><option value="error">错误</option><option value="warning">警告</option></select></label>`;
}

function renderEvidenceRow(feature: EvidenceFeature, index: number): string {
  const props = feature.properties;
  const primary = state.view === "changes" ? String(props.change_type ?? "变化") : String(props.rule_id ?? "问题");
  const secondary = state.view === "changes" ? String((props.candidate_source_ids as string[] | undefined)?.join(", ") ?? "") : String(props.message ?? "");
  const severity = String(props.severity ?? props.match_level ?? "");
  return `<button class="evidence-row" data-feature-index="${index}"><span class="row-index">${String(index + 1).padStart(2, "0")}</span><span class="row-main"><strong>${escapeHtml(primary)}</strong><small>${escapeHtml(secondary)}</small></span><span class="row-tag">${escapeHtml(severity)}</span><span class="row-arrow">›</span></button>`;
}

function bindFilters(): void {
  document.querySelector<HTMLSelectElement>("#change-type-filter")?.addEventListener("change", async (event) => {
    state.changeType = (event.target as HTMLSelectElement).value;
    clearInspector();
    updateUrlState();
    await reloadEvidence();
  });
  document.querySelector<HTMLSelectElement>("#issue-stage-filter")?.addEventListener("change", async (event) => {
    state.issueStage = (event.target as HTMLSelectElement).value;
    clearInspector();
    updateUrlState();
    await reloadEvidence();
  });
  document.querySelector<HTMLSelectElement>("#issue-severity-filter")?.addEventListener("change", async (event) => {
    state.issueSeverity = (event.target as HTMLSelectElement).value;
    clearInspector();
    updateUrlState();
    await reloadEvidence();
  });
  const changeSelect = document.querySelector<HTMLSelectElement>("#change-type-filter");
  if (changeSelect) changeSelect.value = state.changeType;
  const stageSelect = document.querySelector<HTMLSelectElement>("#issue-stage-filter");
  if (stageSelect) stageSelect.value = state.issueStage;
  const severitySelect = document.querySelector<HTMLSelectElement>("#issue-severity-filter");
  if (severitySelect) severitySelect.value = state.issueSeverity;
}

function updateUrlState(): void {
  const url = new URL(window.location.href);
  const values: Record<string, string> = {
    view: state.view,
    run: state.selectedRun?.id ?? "",
    status: state.statusFilter,
    change_type: state.changeType,
    stage: state.issueStage,
    severity: state.issueSeverity
  };
  for (const [key, value] of Object.entries(values)) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  window.history.replaceState({}, "", url);
}

function updateView(): void {
  document.querySelectorAll<HTMLButtonElement>("[data-view]").forEach((button) => button.classList.toggle("active", button.dataset.view === state.view));
  updateUrlState();
  renderDetailPanel();
}

async function loadRuns(): Promise<void> {
  state.loading = true;
  showPageStatus("正在读取运行目录…", "loading");
  try {
    state.runs = await listRuns(state.statusFilter || undefined);
    renderRunList();
    const requested = new URLSearchParams(window.location.search).get("run");
    const selected = state.runs.find((run) => run.id === requested) ?? state.runs[0];
    if (selected) await selectRun(selected.id);
    else {
      state.selectedRun = null;
      renderRunHeader();
      renderDetailPanel();
      updateUrlState();
    }
    document.querySelector("#api-status")!.textContent = "API 已连接";
    showPageStatus("", "info");
  } catch (error) {
    state.error = error instanceof Error ? error.message : "无法连接 API";
    showPageStatus(state.error, "error");
    document.querySelector("#api-status")!.textContent = "API 不可用";
  } finally {
    state.loading = false;
  }
}

async function selectRun(id: string): Promise<void> {
  if (!id) return;
  state.loading = true;
  showPageStatus("正在载入运行证据…", "loading");
  try {
    state.selectedRun = await getRun(id);
    state.changesUnavailable = false;
    clearInspector();
    renderRunList();
    renderRunHeader();
    await loadEvidence();
    state.metrics = await getMetrics(id);
    renderDetailPanel();
    updateMap();
    updateView();
    showPageStatus("", "info");
  } catch (error) {
    showPageStatus(error instanceof Error ? error.message : "无法载入运行", "error");
  } finally {
    state.loading = false;
  }
}

async function loadEvidence(): Promise<void> {
  const run = state.selectedRun;
  if (!run) return;
  try {
    state.changesUnavailable = false;
    const changeParams = new URLSearchParams();
    if (state.changeType) changeParams.set("change_type", state.changeType);
    state.changes = await getAllEvidence(`/api/runs/${run.id}/changes`, changeParams);
  } catch (error) {
    if (error instanceof ApiError && error.code === "evidence_unavailable") {
      state.changes = null;
      state.changesUnavailable = true;
    }
    else throw error;
  }
  const issueParams = new URLSearchParams();
  const issueStage = state.view === "impact" ? "graph" : state.issueStage;
  if (issueStage) issueParams.set("stage", issueStage);
  if (state.issueSeverity) issueParams.set("severity", state.issueSeverity);
  state.issues = await getAllEvidence(`/api/runs/${run.id}/issues`, issueParams);
  renderDetailPanel();
  updateMap();
}

async function reloadEvidence(): Promise<void> {
  showPageStatus("正在更新证据…", "loading");
  try {
    await loadEvidence();
    showPageStatus("", "info");
  } catch (error) {
    showPageStatus(error instanceof Error ? error.message : "无法更新证据", "error");
  }
}

function mapStyle(): StyleSpecification {
  return {
    version: 8,
    sources: {
      osm: {
        type: "raster",
        tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
        tileSize: 256,
        attribution: "© OpenStreetMap contributors",
        maxzoom: 19
      }
    },
    layers: [
      { id: "background", type: "background", paint: { "background-color": "#dfe7e4" } },
      { id: "osm", type: "raster", source: "osm", paint: { "raster-opacity": 0.66 } }
    ]
  };
}

function initializeMap(): void {
  if (state.map) return;
  const container = document.querySelector<HTMLDivElement>("#map");
  if (!container) return;
  state.map = new maplibregl.Map({ container, style: mapStyle(), center: [0, 0], zoom: 2, attributionControl: false });
  state.map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  state.map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");
  state.map.on("load", () => updateMap());
  state.map.on("click", (event) => inspectMapFeature(event));
}

function updateMap(): void {
  const map = state.map;
  if (!map || !map.isStyleLoaded()) return;
  const changes = state.changes ?? { type: "FeatureCollection", features: [] };
  const issues = state.issues ?? { type: "FeatureCollection", features: [] };
  const changeData = { type: "FeatureCollection", features: changes.features } as GeoJSON.FeatureCollection;
  const issueData = { type: "FeatureCollection", features: issues.features } as GeoJSON.FeatureCollection;
  const changeSource = map.getSource("changes") as maplibregl.GeoJSONSource | undefined;
  const issueSource = map.getSource("issues") as maplibregl.GeoJSONSource | undefined;
  if (changeSource) changeSource.setData(changeData);
  else {
    map.addSource("changes", { type: "geojson", data: changeData });
    map.addLayer({ id: "changes-line", type: "line", source: "changes", paint: { "line-color": ["match", ["get", "change_type"], "added", "#14866d", "removed", "#c44747", "geometry_changed", "#d18b24", "attribute_changed", "#3267a8", "geometry_and_attribute_changed", "#8057a6", "split", "#008c95", "merge", "#d15b88", "#67747d"], "line-width": 3.2, "line-opacity": 0.9 } });
  }
  if (issueSource) issueSource.setData(issueData);
  else {
    map.addSource("issues", { type: "geojson", data: issueData });
    map.addLayer({ id: "issues-line", type: "line", source: "issues", paint: { "line-color": ["match", ["get", "severity"], "error", "#a9233b", "warning", "#c9801a", "#6a4c93"], "line-width": 4.6, "line-opacity": 0.95 } });
  }
  if (state.selectedRun) fitToArea(state.selectedRun.area.bbox);
}

function fitToArea(geometry: GeoJSON.Geometry): void {
  if (!state.map || geometry.type !== "Polygon") return;
  const coordinates = geometry.coordinates[0];
  if (!coordinates?.length) return;
  const xs = coordinates.map((point) => point[0]);
  const ys = coordinates.map((point) => point[1]);
  state.map.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]], { padding: 56, maxZoom: 15, duration: 0 });
}

function toggleLayer(layerId: string, buttonId: string): void {
  const map = state.map;
  if (!map || !map.getLayer(layerId)) return;
  const button = document.querySelector<HTMLButtonElement>(buttonId);
  const visible = map.getLayoutProperty(layerId, "visibility") !== "none";
  map.setLayoutProperty(layerId, "visibility", visible ? "none" : "visible");
  button?.classList.toggle("active", !visible);
}

function inspectMapFeature(event: MapMouseEvent): void {
  if (!state.map) return;
  const features = state.map.queryRenderedFeatures(event.point, { layers: ["changes-line", "issues-line"].filter((id) => Boolean(state.map?.getLayer(id))) });
  const feature = features[0];
  if (!feature) return;
  const collection = feature.layer.id === "issues-line" ? state.issues : state.changes;
  const selected = collection?.features.find((item) => item.id === feature.id || item.properties.issue_id === feature.properties?.issue_id || item.properties.change_id === feature.properties?.change_id);
  if (selected) focusFeature(selected);
}

function focusFeature(feature: EvidenceFeature): void {
  state.selectedFeature = feature;
  const inspector = document.querySelector<HTMLDivElement>("#inspector");
  if (!inspector) return;
  const props = feature.properties;
  const entries = Object.entries(props).filter(([key]) => !["actual", "expected", "evidence", "changed_fields"].includes(key));
  inspector.innerHTML = `<div class="inspector-heading"><span class="eyebrow">SELECTED EVIDENCE</span><button id="close-inspector" class="close-button" type="button">×</button><h3>${escapeHtml(props.rule_id ?? props.change_type ?? "证据")}</h3><span class="inspector-id">${escapeHtml(props.issue_id ?? props.change_id ?? feature.id)}</span></div><div class="inspector-properties">${entries.map(([key, value]) => `<div><span>${escapeHtml(key)}</span><strong>${escapeHtml(Array.isArray(value) ? value.join(", ") : value)}</strong></div>`).join("")}</div><div class="inspector-block"><span class="eyebrow">DETAIL</span><pre>${escapeHtml(JSON.stringify({ actual: props.actual, expected: props.expected, evidence: props.evidence, changed_fields: props.changed_fields }, null, 2))}</pre></div>`;
  document.querySelector<HTMLButtonElement>("#close-inspector")?.addEventListener("click", () => {
    clearInspector();
  });
}

renderShell();
initializeMap();
void loadRuns();
