const defaultWidgets = [
  { key: "aws", label: "Apparent Wind Speed", type: "metric", unit: "m/s", enabled: true },
  { key: "aws_kn", label: "Apparent Wind Speed", type: "metric", unit: "kn", enabled: false },
  { key: "awa", label: "Apparent Wind Angle", type: "metric", unit: "deg", enabled: true },
  { key: "tws", label: "True Wind Speed", type: "metric", unit: "m/s", enabled: true },
  { key: "tws_kn", label: "True Wind Speed", type: "metric", unit: "kn", enabled: false },
  { key: "twa", label: "True Wind Angle", type: "metric", unit: "deg", enabled: true },
  { key: "bsp", label: "Boat Speed", type: "metric", unit: "kn", enabled: true },
  { key: "sog", label: "Speed Over Ground", type: "metric", unit: "kn", enabled: false },
  { key: "total_distance_nm", label: "Total Distance", type: "metric", unit: "nm", enabled: false },
  { key: "total_distance_raw", label: "Total Distance Raw", type: "metric", unit: "1/100 nm", enabled: false },
  { key: "selected_speed_kn", label: "Selected Speed", type: "metric", unit: "kn", enabled: false },
  { key: "cog", label: "Course Over Ground", type: "metric", unit: "deg", enabled: false },
  { key: "gwd_deg", label: "Ground Wind Direction", type: "metric", unit: "deg", enabled: false },
  { key: "dep", label: "Depth", type: "metric", unit: "m", enabled: false },
  { key: "temp_c", label: "Temperature", type: "metric", unit: "C", enabled: false },
  { key: "lat", label: "Latitude", type: "metric", unit: "deg", enabled: false },
  { key: "lon", label: "Longitude", type: "metric", unit: "deg", enabled: false },
  { key: "lat_raw", label: "Latitude Raw", type: "metric", unit: "", enabled: false },
  { key: "lon_raw", label: "Longitude Raw", type: "metric", unit: "", enabled: false },
  { key: "gps_time", label: "GPS Time", type: "metric", unit: "", enabled: false },
  { key: "tbs_kn", label: "TBS", type: "metric", unit: "kn", enabled: true },
  { key: "polar_percent", label: "Polar %", type: "metric", unit: "%", enabled: true },
  { key: "vmg_percent", label: "VMG %", type: "metric", unit: "%", enabled: false },
  { key: "target_speed_kn", label: "Target Speed", type: "metric", unit: "kn", enabled: false },
  { key: "target_twa_deg", label: "Target TWA", type: "metric", unit: "deg", enabled: false },
  { key: "actual_vmg_kn", label: "Actual VMG", type: "metric", unit: "kn", enabled: true },
  { key: "target_vmg_kn", label: "Target VMG", type: "metric", unit: "kn", enabled: false },
  { key: "mode", label: "Polar Mode", type: "metric", unit: "", enabled: false },
  { key: "speed_source", label: "Speed Source", type: "metric", unit: "", enabled: false },
  { key: "trend_speed", label: "Speed Trend", type: "trend", enabled: true },
  { key: "trend_polar", label: "Polar Trend", type: "trend", enabled: false },
  { key: "frames_seen", label: "Frame Health", type: "text", enabled: false }
];

const defaultDashboardLayout = {
  columns: 0,
  rows: 0,
  box_width: 320,
  box_height: 190
};

const defaultLogFields = [
  "updated_at",
  "aws",
  "aws_kn",
  "awa",
  "tws",
  "tws_kn",
  "twa",
  "bsp",
  "sog",
  "total_distance_nm",
  "total_distance_raw",
  "selected_speed_kn",
  "cog",
  "gwd_deg",
  "dep",
  "temp_c",
  "lat",
  "lon",
  "lat_raw",
  "lon_raw",
  "gps_time",
  "mode",
  "tbs_kn",
  "polar_percent",
  "vmg_percent",
  "actual_vmg_kn",
  "target_twa_deg",
  "target_speed_kn",
  "target_vmg_kn"
];

const defaultRuntimeConfig = {
  polar_file: "",
  speed_source: "bsp",
  update_rate: 1.0,
  orc_tn_factor: 1.0,
  damping_enabled: false,
  damping_tau_s: 0.0,
  damping_factors: {
    tbs_kn: 1.0,
    polar_percent: 1.0,
    actual_vmg_kn: 1.0,
    target_twa_deg: 0.0,
    target_speed_kn: 0.0,
    target_vmg_kn: 0.0
  },
  gps_time_sync_enabled: false,
  gps_time_sync_use_sudo: false,
  gps_time_sync_method: "date",
  gps_time_sync_threshold_s: 2.0,
  gps_time_sync_cooldown_s: 300.0,
  auto_logging_enabled: false,
  log_fields: [...defaultLogFields]
};

const defaultAppearanceConfig = {
  theme_mode: "day"
};

let widgets = structuredClone(defaultWidgets);
let latestState = {};
let trend = [];
let phoneRows = ["tws", "twa", "tbs_kn"];
let dashboardLayout = { ...defaultDashboardLayout };
let profileRuntimeConfig = { ...defaultRuntimeConfig };
let profileAppearanceConfig = { ...defaultAppearanceConfig };
let layoutSignature = "";
let currentProfileId = "";
let currentProfileUpdatedAt = "";
let profileAutosaveTimer = null;
let profileAutosaveInFlight = false;
let profileAutosavePending = false;
let profileSyncTimer = null;
let runtimeInputsDirty = false;
let availablePolarFiles = [];
let availableLogFields = [...defaultLogFields];

const dashboard = document.getElementById("dashboard");
const widgetConfig = document.getElementById("widgetConfig");
const connLabel = document.getElementById("connection");
const profileSelect = document.getElementById("profileSelect");
const profileName = document.getElementById("profileName");
const polarFileInput = document.getElementById("polarFile");
const speedSourceInput = document.getElementById("speedSource");
const updateRateInput = document.getElementById("updateRate");
const orcTnFactorInput = document.getElementById("orcTnFactor");
const dampingEnabledInput = document.getElementById("dampingEnabled");
const dampingTauInput = document.getElementById("dampingTau");
const dampingFactorTbsInput = document.getElementById("dampingFactorTbs");
const dampingFactorPolarInput = document.getElementById("dampingFactorPolar");
const dampingFactorActualVmgInput = document.getElementById("dampingFactorActualVmg");
const dampingFactorTargetTwaInput = document.getElementById("dampingFactorTargetTwa");
const dampingFactorTargetSpeedInput = document.getElementById("dampingFactorTargetSpeed");
const dampingFactorTargetVmgInput = document.getElementById("dampingFactorTargetVmg");
const gpsTimeSyncEnabledInput = document.getElementById("gpsTimeSyncEnabled");
const gpsTimeSyncUseSudoInput = document.getElementById("gpsTimeSyncUseSudo");
const gpsTimeSyncMethodInput = document.getElementById("gpsTimeSyncMethod");
const gpsTimeSyncThresholdInput = document.getElementById("gpsTimeSyncThreshold");
const gpsTimeSyncCooldownInput = document.getElementById("gpsTimeSyncCooldown");
const autoLoggingEnabledInput = document.getElementById("autoLoggingEnabled");
const phoneRowCountInput = document.getElementById("phoneRowCount");
const phoneRow1 = document.getElementById("phoneRow1");
const phoneRow2 = document.getElementById("phoneRow2");
const phoneRow3 = document.getElementById("phoneRow3");
const phoneRow4 = document.getElementById("phoneRow4");
const gridColumnsInput = document.getElementById("gridColumns");
const gridRowsInput = document.getElementById("gridRows");
const boxWidthInput = document.getElementById("boxWidth");
const boxHeightInput = document.getElementById("boxHeight");
const themeModeInput = document.getElementById("themeMode");
const connDiagnostics = document.getElementById("connDiagnostics");
const maxValuesPanel = document.getElementById("maxValuesPanel");
const maxValuesResetRamBtn = document.getElementById("maxValuesResetRam");
const maxValuesResetPersistentBtn = document.getElementById("maxValuesResetPersistent");
const logFileNameInput = document.getElementById("logFileName");
const logFieldList = document.getElementById("logFieldList");
const logFieldsSelectAllBtn = document.getElementById("logFieldsSelectAll");
const logFieldsClearAllBtn = document.getElementById("logFieldsClearAll");
const logStatus = document.getElementById("logStatus");
const logStartBtn = document.getElementById("logStart");
const logStopBtn = document.getElementById("logStop");
const toastHost = document.getElementById("toastHost");

const queryParams = new URLSearchParams(window.location.search);
const normalizedPath = String(window.location.pathname || "/").replace(/\/+$/, "") || "/";

function isEnabledQueryFlag(name) {
  const raw = String(queryParams.get(name) || "").trim().toLowerCase();
  return raw === "1" || raw === "true" || raw === "yes" || raw === "on";
}

const pathControlsMode = normalizedPath === "/controls"
  || normalizedPath === "/phone-controls"
  || normalizedPath === "/kiosk-phone-controls";
const pathPhoneMode = normalizedPath === "/phone"
  || normalizedPath === "/phone-controls"
  || normalizedPath === "/kiosk-phone"
  || normalizedPath === "/kiosk-phone-controls";

const showControls = isEnabledQueryFlag("controls") || pathControlsMode;
const forcePhoneRows = isEnabledQueryFlag("phone")
  || String(queryParams.get("layout") || "").trim().toLowerCase() === "phone"
  || pathPhoneMode;
if (!showControls) {
  document.body.classList.add("clean-view");
}

const THEME_STORAGE_KEY = "fdxpolar.theme_mode";

function isEditingRuntimeInputs() {
  const active = document.activeElement;
  const editingLogFields = Boolean(logFieldList && active && logFieldList.contains(active));
  return active === polarFileInput
    || active === speedSourceInput
    || active === updateRateInput
    || active === orcTnFactorInput
    || active === dampingEnabledInput
    || active === dampingTauInput
    || active === dampingFactorTbsInput
    || active === dampingFactorPolarInput
    || active === dampingFactorActualVmgInput
    || active === dampingFactorTargetTwaInput
    || active === dampingFactorTargetSpeedInput
    || active === dampingFactorTargetVmgInput
    || active === gpsTimeSyncEnabledInput
    || active === gpsTimeSyncUseSudoInput
    || active === gpsTimeSyncMethodInput
    || active === gpsTimeSyncThresholdInput
    || active === gpsTimeSyncCooldownInput
    || active === autoLoggingEnabledInput
    || editingLogFields;
}

function markRuntimeInputsDirty() {
  runtimeInputsDirty = true;
}

function clearRuntimeInputsDirty() {
  runtimeInputsDirty = false;
}

function clampNumber(value, fallback, min, max) {
  const parsed = Number(value);
  if (Number.isNaN(parsed)) return fallback;
  return Math.max(min, Math.min(max, parsed));
}

function normalizeDampingFactors(raw) {
  const source = raw && typeof raw === "object" ? raw : {};
  return {
    tbs_kn: clampNumber(source.tbs_kn, defaultRuntimeConfig.damping_factors.tbs_kn, 0, 8),
    polar_percent: clampNumber(source.polar_percent, defaultRuntimeConfig.damping_factors.polar_percent, 0, 8),
    actual_vmg_kn: clampNumber(source.actual_vmg_kn, defaultRuntimeConfig.damping_factors.actual_vmg_kn, 0, 8),
    target_twa_deg: clampNumber(source.target_twa_deg, defaultRuntimeConfig.damping_factors.target_twa_deg, 0, 8),
    target_speed_kn: clampNumber(source.target_speed_kn, defaultRuntimeConfig.damping_factors.target_speed_kn, 0, 8),
    target_vmg_kn: clampNumber(source.target_vmg_kn, defaultRuntimeConfig.damping_factors.target_vmg_kn, 0, 8)
  };
}

function normalizeLogFields(raw, allowed = availableLogFields) {
  const source = Array.isArray(raw) ? raw : defaultLogFields;
  const fallback = allowed.length ? allowed : defaultLogFields;
  const allowedSet = new Set(fallback);
  const seen = new Set();
  const normalized = [];

  source.forEach((item) => {
    const key = String(item || "").trim();
    if (allowedSet.has(key) && !seen.has(key)) {
      normalized.push(key);
      seen.add(key);
    }
  });

  return normalized.length ? normalized : [...fallback];
}

function normalizeRuntimeConfig(raw) {
  const source = raw && typeof raw === "object" ? raw : {};
  const speed = source.speed_source === "sog" ? "sog" : "bsp";
  const polarFile = String(source.polar_file || "").trim();
  const gpsSyncMethod = source.gps_time_sync_method === "timedatectl" ? "timedatectl" : "date";
  return {
    polar_file: polarFile,
    speed_source: speed,
    update_rate: clampNumber(source.update_rate, defaultRuntimeConfig.update_rate, 0.2, 10),
    orc_tn_factor: clampNumber(source.orc_tn_factor, defaultRuntimeConfig.orc_tn_factor, 0.5, 1.5),
    damping_enabled: Boolean(source.damping_enabled),
    damping_tau_s: clampNumber(source.damping_tau_s, defaultRuntimeConfig.damping_tau_s, 0, 30),
    damping_factors: normalizeDampingFactors(source.damping_factors),
    gps_time_sync_enabled: Boolean(source.gps_time_sync_enabled),
    gps_time_sync_use_sudo: Boolean(source.gps_time_sync_use_sudo),
    gps_time_sync_method: gpsSyncMethod,
    gps_time_sync_threshold_s: clampNumber(source.gps_time_sync_threshold_s, defaultRuntimeConfig.gps_time_sync_threshold_s, 0.5, 120),
    gps_time_sync_cooldown_s: clampNumber(source.gps_time_sync_cooldown_s, defaultRuntimeConfig.gps_time_sync_cooldown_s, 5, 86400),
    auto_logging_enabled: Boolean(source.auto_logging_enabled),
    log_fields: normalizeLogFields(source.log_fields)
  };
}

function normalizeAppearanceConfig(raw) {
  const source = raw && typeof raw === "object" ? raw : {};
  const themeMode = source.theme_mode === "night" ? "night" : "day";
  return {
    theme_mode: themeMode
  };
}

function normalizeHexColor(value) {
  const text = String(value || "").trim();
  return /^#[0-9a-fA-F]{6}$/.test(text) ? text.toLowerCase() : "";
}

function applyThemeMode(themeMode) {
  document.body.classList.toggle("theme-night", themeMode === "night");
}

function buildConnectionDiagnostics(state) {
  const status = String(state?.status || "unknown");
  const health = String(state?.serial_health || "unknown");
  const staleSecs = state?.seconds_since_valid_frame;
  const err = String(state?.last_error || "");
  const lines = [];

  lines.push(`Status: ${status}`);
  lines.push(`Serial health: ${health}${health === "stale" && staleSecs !== undefined && staleSecs !== null ? ` (${staleSecs}s)` : ""}`);

  if (status === "error" && err) {
    lines.push(`Error: ${err}`);
    const errLow = err.toLowerCase();
    if (errLow.includes("no such file") || errLow.includes("cannot open") || errLow.includes("file not found")) {
      lines.push("Hint: Serial device missing. Check /dev/tty* path and USB adapter.");
    } else if (errLow.includes("permission denied")) {
      lines.push("Hint: Permission denied. Add user to dialout/uucp group or run with proper device permissions.");
    } else if (errLow.includes("resource busy") || errLow.includes("in use")) {
      lines.push("Hint: Serial port busy. Close other NX2/serial tools using this port.");
    }
  } else if (health === "waiting") {
    lines.push("No serial bytes detected yet. Check port, cable, and NX2 power.");
  } else if (health === "warming") {
    lines.push("Warmup in progress after baud switch. Waiting for stable FDX frames.");
  } else if (health === "stale") {
    lines.push("No valid NX2 frames recently. Check baud settings (4800/19200), FDX request, and bus activity.");
  } else if (health === "ok") {
    lines.push("Serial stream healthy.");
  }

  const gpsSyncEnabled = Boolean(state?.gps_time_sync_enabled);
  const gpsSyncUseSudo = Boolean(state?.gps_time_sync_use_sudo);
  const gpsSyncMethod = String(state?.gps_time_sync_method || "date");
  const gpsSyncStatus = String(state?.gps_time_sync_last_status || (gpsSyncEnabled ? "idle" : "disabled"));
  const gpsSyncOffset = state?.gps_time_sync_last_offset_s;
  const gpsSyncErr = String(state?.gps_time_sync_last_error || "");
  lines.push(`GPS sync: ${gpsSyncEnabled ? "enabled" : "disabled"} (${gpsSyncStatus}, method=${gpsSyncMethod}, sudo=${gpsSyncUseSudo ? "on" : "off"})`);
  if (gpsSyncOffset !== undefined && gpsSyncOffset !== null) {
    lines.push(`GPS sync offset: ${gpsSyncOffset}s`);
  }
  if (gpsSyncErr) {
    lines.push(`GPS sync error: ${gpsSyncErr}`);
    const errLow = gpsSyncErr.toLowerCase();
    if (errLow.includes("permission denied") || errLow.includes("operation not permitted") || errLow.includes("a password is required")) {
      lines.push("Hint: Enable 'GPS Sync via sudo' and allow NOPASSWD for 'date -u -s ...' in sudoers.");
    }
  }

  return lines.join("\n");
}

function renderConnectionDiagnostics(state) {
  if (!connDiagnostics) return;
  connDiagnostics.textContent = buildConnectionDiagnostics(state || latestState || {});
}

function formatMaxValue(value, decimals = 2) {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  return Number(value).toFixed(decimals);
}

function renderMaxValuesPanel(state) {
  if (!maxValuesPanel) return;
  const source = state || latestState || {};
  const ram = source.max_values_ram || {};
  const persistent = source.max_values_persistent || {};

  const lines = [
    "Persistent:",
    `  TWS m/s: ${formatMaxValue(persistent.tws, 2)}    SOG kn: ${formatMaxValue(persistent.sog, 2)}`,
    `  BSP kn:  ${formatMaxValue(persistent.bsp, 2)}    VMG kn: ${formatMaxValue(persistent.actual_vmg_kn, 2)}`,
    "RAM (this boot):",
    `  TWS m/s: ${formatMaxValue(ram.tws, 2)}    SOG kn: ${formatMaxValue(ram.sog, 2)}`,
    `  BSP kn:  ${formatMaxValue(ram.bsp, 2)}    VMG kn: ${formatMaxValue(ram.actual_vmg_kn, 2)}`,
  ];
  maxValuesPanel.textContent = lines.join("\n");
}

async function refreshMaxValuesStatus() {
  try {
    const res = await fetch("/api/max-values");
    if (!res.ok) return;
    const data = await res.json();
    latestState = {
      ...latestState,
      max_values_ram: data.ram || {},
      max_values_persistent: data.persistent || {}
    };
    renderMaxValuesPanel(latestState);
  } catch {
    // Leave last known values.
  }
}

async function resetMaxValues(scope) {
  const endpoint = scope === "persistent" ? "/api/max-values/reset-persistent" : "/api/max-values/reset-ram";
  try {
    const response = await fetch(endpoint, { method: "POST" });
    if (!response.ok) {
      const detail = await parseErrorResponse(response);
      showToast(`Max reset failed: ${detail}`, "err");
      return;
    }
    const data = await response.json();
    const values = data.max_values || {};
    latestState = {
      ...latestState,
      max_values_ram: values.ram || {},
      max_values_persistent: values.persistent || {}
    };
    renderMaxValuesPanel(latestState);
    showToast(scope === "persistent" ? "Persistent max values reset" : "RAM max values reset", "ok");
  } catch {
    showToast("Max reset failed: network error", "err");
  }
}

function saveThemeModeToStorage(themeMode) {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, themeMode);
  } catch {
    // Ignore storage failures.
  }
}

function loadThemeModeFromStorage() {
  try {
    const value = window.localStorage.getItem(THEME_STORAGE_KEY);
    return value === "night" ? "night" : "day";
  } catch {
    return "day";
  }
}

function getLogFieldLabel(field) {
  const widget = defaultWidgets.find((w) => w.key === field);
  if (widget) {
    return widget.unit ? `${widget.label} (${widget.unit})` : widget.label;
  }
  if (field === "updated_at") return "Timestamp";
  if (field === "mode") return "Polar Mode";
  return field;
}

function renderLogFieldSelector(selectedFields, options = availableLogFields) {
  if (!logFieldList) return;

  const allowed = Array.isArray(options) && options.length ? options : defaultLogFields;
  const selected = new Set(normalizeLogFields(selectedFields, allowed));
  logFieldList.innerHTML = "";

  allowed.forEach((field) => {
    const item = document.createElement("label");
    item.className = "log-field-item";

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = field;
    checkbox.checked = selected.has(field);
    checkbox.addEventListener("change", markRuntimeInputsDirty);

    const text = document.createElement("span");
    text.textContent = getLogFieldLabel(field);

    item.appendChild(checkbox);
    item.appendChild(text);
    logFieldList.appendChild(item);
  });
}

function collectSelectedLogFieldsFromUi() {
  if (!logFieldList) return normalizeLogFields(profileRuntimeConfig.log_fields);

  const selected = Array.from(logFieldList.querySelectorAll('input[type="checkbox"]:checked'))
    .map((el) => String(el.value || "").trim())
    .filter(Boolean);

  return normalizeLogFields(selected);
}

function setAllLogFieldCheckboxes(checked) {
  if (!logFieldList) return;
  Array.from(logFieldList.querySelectorAll('input[type="checkbox"]')).forEach((el) => {
    el.checked = checked;
  });
  runtimeInputsDirty = true;
}

function collectRuntimeConfigFromInputs() {
  return normalizeRuntimeConfig({
    polar_file: polarFileInput ? polarFileInput.value : defaultRuntimeConfig.polar_file,
    speed_source: speedSourceInput ? speedSourceInput.value : defaultRuntimeConfig.speed_source,
    update_rate: updateRateInput ? updateRateInput.value : defaultRuntimeConfig.update_rate,
    orc_tn_factor: orcTnFactorInput ? orcTnFactorInput.value : defaultRuntimeConfig.orc_tn_factor,
    damping_enabled: dampingEnabledInput ? dampingEnabledInput.value === "on" : defaultRuntimeConfig.damping_enabled,
    damping_tau_s: dampingTauInput ? dampingTauInput.value : defaultRuntimeConfig.damping_tau_s,
    damping_factors: {
      tbs_kn: dampingFactorTbsInput ? dampingFactorTbsInput.value : defaultRuntimeConfig.damping_factors.tbs_kn,
      polar_percent: dampingFactorPolarInput ? dampingFactorPolarInput.value : defaultRuntimeConfig.damping_factors.polar_percent,
      actual_vmg_kn: dampingFactorActualVmgInput ? dampingFactorActualVmgInput.value : defaultRuntimeConfig.damping_factors.actual_vmg_kn,
      target_twa_deg: dampingFactorTargetTwaInput ? dampingFactorTargetTwaInput.value : defaultRuntimeConfig.damping_factors.target_twa_deg,
      target_speed_kn: dampingFactorTargetSpeedInput ? dampingFactorTargetSpeedInput.value : defaultRuntimeConfig.damping_factors.target_speed_kn,
      target_vmg_kn: dampingFactorTargetVmgInput ? dampingFactorTargetVmgInput.value : defaultRuntimeConfig.damping_factors.target_vmg_kn
    },
    gps_time_sync_enabled: gpsTimeSyncEnabledInput ? gpsTimeSyncEnabledInput.value === "on" : defaultRuntimeConfig.gps_time_sync_enabled,
    gps_time_sync_use_sudo: gpsTimeSyncUseSudoInput ? gpsTimeSyncUseSudoInput.value === "on" : defaultRuntimeConfig.gps_time_sync_use_sudo,
    gps_time_sync_method: gpsTimeSyncMethodInput ? gpsTimeSyncMethodInput.value : defaultRuntimeConfig.gps_time_sync_method,
    gps_time_sync_threshold_s: gpsTimeSyncThresholdInput ? gpsTimeSyncThresholdInput.value : defaultRuntimeConfig.gps_time_sync_threshold_s,
    gps_time_sync_cooldown_s: gpsTimeSyncCooldownInput ? gpsTimeSyncCooldownInput.value : defaultRuntimeConfig.gps_time_sync_cooldown_s,
    auto_logging_enabled: autoLoggingEnabledInput ? autoLoggingEnabledInput.value === "on" : defaultRuntimeConfig.auto_logging_enabled,
    log_fields: collectSelectedLogFieldsFromUi()
  });
}

function renderPolarFileOptions(files, selected) {
  if (!polarFileInput) return;

  const normalized = Array.isArray(files) ? files : [];
  availablePolarFiles = normalized;
  polarFileInput.innerHTML = "";

  if (!normalized.length) {
    const empty = document.createElement("option");
    empty.value = "";
    empty.textContent = "No polar files";
    polarFileInput.appendChild(empty);
    polarFileInput.value = "";
    polarFileInput.disabled = true;
    return;
  }

  polarFileInput.disabled = false;
  normalized.forEach((fileName) => {
    const option = document.createElement("option");
    option.value = fileName;
    option.textContent = fileName;
    polarFileInput.appendChild(option);
  });

  const resolved = (selected && normalized.includes(selected)) ? selected : normalized[0];
  polarFileInput.value = resolved;
}

async function loadPolarFiles(preferredFile = "") {
  try {
    const res = await fetch("/api/polar-files");
    if (!res.ok) {
      const detail = await parseErrorResponse(res);
      showToast(`Polar files unavailable: ${detail}`, "err");
      renderPolarFileOptions([], "");
      return;
    }

    const data = await res.json();
    const files = Array.isArray(data.files) ? data.files : [];
    const selected = String(data.selected || "");
    const desired = preferredFile && files.includes(preferredFile) ? preferredFile : selected;
    renderPolarFileOptions(files, desired);
  } catch {
    renderPolarFileOptions([], "");
  }
}

async function postRuntimeConfig(runtimeConfig) {
  return fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(runtimeConfig)
  });
}

async function getActiveProfileId() {
  try {
    const res = await fetch("/api/active-profile");
    if (!res.ok) return "";
    const data = await res.json();
    return typeof data.profile_id === "string" ? data.profile_id : "";
  } catch {
    return "";
  }
}

async function setActiveProfileId(profileId) {
  if (!profileId) return;
  try {
    await fetch("/api/active-profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile_id: profileId })
    });
  } catch {
    // Keep local selection even if this call fails.
  }
}

function fmt(value, decimals = 2) {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  return Number(value).toFixed(decimals);
}

function fmtWindAngle(value, decimals = 1) {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  const side = value >= 0 ? "S <" : "> P";
  return `${Math.abs(Number(value)).toFixed(decimals)} ${side}`;
}

function syncRuntimeInputsFromState(state) {
  if (!state || typeof state !== "object") return;

  if (runtimeInputsDirty || isEditingRuntimeInputs()) {
    return;
  }

  if (polarFileInput && state.polar_file) {
    const selected = String(state.polar_file);
    if (availablePolarFiles.includes(selected)) {
      polarFileInput.value = selected;
    }
  }

  if (speedSourceInput && state.speed_source) {
    speedSourceInput.value = String(state.speed_source);
  }

  if (updateRateInput && document.activeElement !== updateRateInput && state.update_rate !== undefined && state.update_rate !== null) {
    updateRateInput.value = String(state.update_rate);
  }

  if (orcTnFactorInput && document.activeElement !== orcTnFactorInput && state.orc_tn_factor !== undefined && state.orc_tn_factor !== null) {
    orcTnFactorInput.value = String(state.orc_tn_factor);
  }

  if (dampingEnabledInput && state.damping_enabled !== undefined && state.damping_enabled !== null) {
    dampingEnabledInput.value = state.damping_enabled ? "on" : "off";
  }

  if (dampingTauInput && document.activeElement !== dampingTauInput && state.damping_tau_s !== undefined && state.damping_tau_s !== null) {
    dampingTauInput.value = String(state.damping_tau_s);
  }

  const dampingFactors = normalizeDampingFactors(state.damping_factors);
  if (dampingFactorTbsInput && document.activeElement !== dampingFactorTbsInput) {
    dampingFactorTbsInput.value = String(dampingFactors.tbs_kn);
  }
  if (dampingFactorPolarInput && document.activeElement !== dampingFactorPolarInput) {
    dampingFactorPolarInput.value = String(dampingFactors.polar_percent);
  }
  if (dampingFactorActualVmgInput && document.activeElement !== dampingFactorActualVmgInput) {
    dampingFactorActualVmgInput.value = String(dampingFactors.actual_vmg_kn);
  }
  if (dampingFactorTargetTwaInput && document.activeElement !== dampingFactorTargetTwaInput) {
    dampingFactorTargetTwaInput.value = String(dampingFactors.target_twa_deg);
  }
  if (dampingFactorTargetSpeedInput && document.activeElement !== dampingFactorTargetSpeedInput) {
    dampingFactorTargetSpeedInput.value = String(dampingFactors.target_speed_kn);
  }
  if (dampingFactorTargetVmgInput && document.activeElement !== dampingFactorTargetVmgInput) {
    dampingFactorTargetVmgInput.value = String(dampingFactors.target_vmg_kn);
  }

  if (gpsTimeSyncEnabledInput && state.gps_time_sync_enabled !== undefined && state.gps_time_sync_enabled !== null) {
    gpsTimeSyncEnabledInput.value = state.gps_time_sync_enabled ? "on" : "off";
  }

  if (gpsTimeSyncUseSudoInput && state.gps_time_sync_use_sudo !== undefined && state.gps_time_sync_use_sudo !== null) {
    gpsTimeSyncUseSudoInput.value = state.gps_time_sync_use_sudo ? "on" : "off";
  }

  if (gpsTimeSyncMethodInput && state.gps_time_sync_method) {
    gpsTimeSyncMethodInput.value = state.gps_time_sync_method === "timedatectl" ? "timedatectl" : "date";
  }

  if (gpsTimeSyncThresholdInput && document.activeElement !== gpsTimeSyncThresholdInput && state.gps_time_sync_threshold_s !== undefined && state.gps_time_sync_threshold_s !== null) {
    gpsTimeSyncThresholdInput.value = String(state.gps_time_sync_threshold_s);
  }

  if (gpsTimeSyncCooldownInput && document.activeElement !== gpsTimeSyncCooldownInput && state.gps_time_sync_cooldown_s !== undefined && state.gps_time_sync_cooldown_s !== null) {
    gpsTimeSyncCooldownInput.value = String(state.gps_time_sync_cooldown_s);
  }

  if (autoLoggingEnabledInput && state.auto_logging_enabled !== undefined && state.auto_logging_enabled !== null) {
    autoLoggingEnabledInput.value = state.auto_logging_enabled ? "on" : "off";
  }

  if (state.log_fields !== undefined) {
    renderLogFieldSelector(normalizeLogFields(state.log_fields));
  }
}

function showToast(message, kind = "ok") {
  if (!toastHost || !message) return;
  const toast = document.createElement("div");
  toast.className = `toast ${kind === "err" ? "err" : "ok"}`;
  toast.textContent = message;
  toastHost.appendChild(toast);

  requestAnimationFrame(() => {
    toast.classList.add("show");
  });

  window.setTimeout(() => {
    toast.classList.remove("show");
    window.setTimeout(() => toast.remove(), 180);
  }, 2400);
}

async function parseErrorResponse(response) {
  let detail = `HTTP ${response.status}`;
  try {
    const data = await response.json();
    if (data && typeof data.detail === "string" && data.detail.trim()) {
      detail = data.detail.trim();
    }
  } catch {
    // Keep fallback detail.
  }
  return detail;
}

function createCard(title, metric, sub = "") {
  const card = document.createElement("article");
  card.className = "card";
  card.innerHTML = `<h3>${title}</h3><div class="metric">${metric}</div><div class="sub">${sub}</div>`;
  return card;
}

function isPhonePortraitClean() {
  if (!document.body.classList.contains("clean-view")) {
    return false;
  }

  if (forcePhoneRows) {
    return true;
  }

  const strictMedia = window.matchMedia("(max-width: 760px) and (orientation: portrait)").matches;
  if (strictMedia) {
    return true;
  }

  // Fullscreen/kiosk browsers can expose a wider layout viewport than Firefox/Chrome mobile tabs.
  const coarsePointer = window.matchMedia("(pointer: coarse)").matches;
  const viewportWidth = Number(window.innerWidth) || 0;
  const viewportHeight = Number(window.innerHeight) || 0;
  const screenWidth = Number(window.screen?.width) || 0;
  const screenHeight = Number(window.screen?.height) || 0;
  const shortSide = Math.min(...[viewportWidth, viewportHeight, screenWidth, screenHeight].filter((n) => n > 0));
  const portraitLike = viewportHeight >= viewportWidth;

  return coarsePointer && portraitLike && shortSide > 0 && shortSide <= 900;
}

function getWidgetByKey(key) {
  return widgets.find((w) => w.key === key) || null;
}

function hydrateWidgets(profileWidgets) {
  if (!Array.isArray(profileWidgets) || profileWidgets.length === 0) {
    return structuredClone(defaultWidgets);
  }

  const byKey = new Map(profileWidgets.map((w) => [w.key, w]));
  const merged = profileWidgets.map((w) => {
    const base = defaultWidgets.find((d) => d.key === w.key);
    return base ? { ...base, ...w } : w;
  });

  for (const def of defaultWidgets) {
    if (!byKey.has(def.key)) {
      merged.push({ ...def });
    }
  }

  return merged;
}

function normalizePhoneRowCount(value) {
  return clampInt(value, 3, 1, 4);
}

function normalizePhoneRows(rows, rowCount = 3) {
  const count = normalizePhoneRowCount(rowCount);
  const defaults = ["tws", "twa", "tbs_kn", "polar_percent"];
  const source = Array.isArray(rows) ? rows : [];
  const normalized = [];

  for (let idx = 0; idx < count; idx += 1) {
    const key = source[idx];
    if (key === "target_speed_kn") {
      normalized.push("tbs_kn");
    } else {
      normalized.push(key || defaults[idx]);
    }
  }

  return normalized;
}

function clampInt(value, fallback, min, max) {
  const parsed = Number.parseInt(String(value), 10);
  if (Number.isNaN(parsed)) return fallback;
  return Math.max(min, Math.min(max, parsed));
}

function normalizeDashboardLayout(layout) {
  const source = layout && typeof layout === "object" ? layout : {};
  return {
    columns: clampInt(source.columns, defaultDashboardLayout.columns, 0, 8),
    rows: clampInt(source.rows, defaultDashboardLayout.rows, 0, 12),
    box_width: clampInt(source.box_width, defaultDashboardLayout.box_width, 180, 1200),
    box_height: clampInt(source.box_height, defaultDashboardLayout.box_height, 120, 800)
  };
}

function applyDashboardLayoutStyles() {
  if (isPhonePortraitClean()) {
    const portraitRows = Math.max(1, phoneRows.length || 1);
    dashboard.style.gridTemplateColumns = "1fr";
    dashboard.style.gridTemplateRows = `repeat(${portraitRows}, minmax(0, 1fr))`;
    dashboard.style.gridAutoRows = "minmax(0, 1fr)";
    Array.from(dashboard.children).forEach((card) => {
      card.style.minHeight = "";
    });
    return;
  }

  const columns = dashboardLayout.columns;
  const rows = dashboardLayout.rows;
  const boxWidth = dashboardLayout.box_width;
  const boxHeight = dashboardLayout.box_height;

  dashboard.style.gridTemplateColumns = columns > 0
    ? `repeat(${columns}, minmax(${boxWidth}px, 1fr))`
    : `repeat(auto-fit, minmax(${boxWidth}px, 1fr))`;
  dashboard.style.gridTemplateRows = rows > 0 ? `repeat(${rows}, minmax(${boxHeight}px, auto))` : "";
  dashboard.style.gridAutoRows = `minmax(${boxHeight}px, auto)`;

  Array.from(dashboard.children).forEach((card) => {
    card.style.minHeight = `${boxHeight}px`;
  });
}

function renderLayoutControls() {
  if (!gridColumnsInput || !gridRowsInput || !boxWidthInput || !boxHeightInput) return;

  gridColumnsInput.value = String(dashboardLayout.columns);
  gridRowsInput.value = String(dashboardLayout.rows);
  boxWidthInput.value = String(dashboardLayout.box_width);
  boxHeightInput.value = String(dashboardLayout.box_height);

  const onLayoutChange = () => {
    dashboardLayout = normalizeDashboardLayout({
      columns: gridColumnsInput.value,
      rows: gridRowsInput.value,
      box_width: boxWidthInput.value,
      box_height: boxHeightInput.value
    });
    renderLayoutControls();
    renderDashboard();
    scheduleProfileAutosave();
  };

  gridColumnsInput.onchange = onLayoutChange;
  gridRowsInput.onchange = onLayoutChange;
  boxWidthInput.onchange = onLayoutChange;
  boxHeightInput.onchange = onLayoutChange;
}

function applyProfileData(profile) {
  profileName.value = profile.name || "";
  widgets = hydrateWidgets(profile.widgets);
  const configuredRows = Array.isArray(profile.phone_rows) ? profile.phone_rows.length : 3;
  phoneRows = normalizePhoneRows(profile.phone_rows, configuredRows);
  dashboardLayout = normalizeDashboardLayout(profile.dashboard_layout);
  profileRuntimeConfig = normalizeRuntimeConfig(profile.runtime_config);
  profileAppearanceConfig = normalizeAppearanceConfig(profile.appearance_config);
  renderWidgetConfig();
  renderPhoneRowSelectors();
  renderLayoutControls();
  if (themeModeInput) {
    themeModeInput.value = profileAppearanceConfig.theme_mode;
  }
  applyThemeMode(profileAppearanceConfig.theme_mode);
  saveThemeModeToStorage(profileAppearanceConfig.theme_mode);
  clearRuntimeInputsDirty();
  syncRuntimeInputsFromState(profileRuntimeConfig);
  renderDashboard();
  currentProfileUpdatedAt = profile.updated_at || "";
}

function getProfilePayload() {
  const widgetsWithColor = widgets.map((w) => ({
    ...w,
    value_color: normalizeHexColor(w.value_color)
  }));

  return {
    name: profileName.value.trim() || "Unnamed",
    widgets: widgetsWithColor,
    phone_rows: [...phoneRows],
    dashboard_layout: dashboardLayout,
    runtime_config: profileRuntimeConfig,
    appearance_config: profileAppearanceConfig
  };
}

function scheduleProfileAutosave() {
  if (!showControls) return;
  const id = profileSelect.value;
  if (!id) return;

  if (profileAutosaveTimer) {
    clearTimeout(profileAutosaveTimer);
  }

  profileAutosaveTimer = window.setTimeout(() => {
    autoSaveCurrentProfile().catch(() => {
      showToast("Profile autosave failed: network error", "err");
    });
  }, 450);
}

async function autoSaveCurrentProfile() {
  const id = profileSelect.value;
  if (!id) return;

  if (profileAutosaveInFlight) {
    profileAutosavePending = true;
    return;
  }

  profileAutosaveInFlight = true;
  try {
    const response = await fetch(`/api/profiles/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(getProfilePayload())
    });
    if (!response.ok) {
      const detail = await parseErrorResponse(response);
      showToast(`Profile autosave failed: ${detail}`, "err");
      return;
    }

    const updatedProfile = await response.json();
    currentProfileId = id;
    currentProfileUpdatedAt = updatedProfile.updated_at || currentProfileUpdatedAt;
  } finally {
    profileAutosaveInFlight = false;
    if (profileAutosavePending) {
      profileAutosavePending = false;
      scheduleProfileAutosave();
    }
  }
}

async function syncProfileIfChanged() {
  if (showControls) return;
  const id = currentProfileId || profileSelect.value;
  if (!id) return;

  try {
    const res = await fetch(`/api/profiles/${id}`);
    if (!res.ok) return;
    const profile = await res.json();
    const updatedAt = profile.updated_at || "";
    if (updatedAt && updatedAt === currentProfileUpdatedAt) {
      return;
    }

    applyProfileData(profile);
    currentProfileId = id;
  } catch {
    // Keep last known view; websocket state updates still continue.
  }
}

function renderWidgetCard(w) {
  if (!w) return null;

  if (w.type === "metric") {
    const title = w.unit ? `${w.label} (${w.unit})` : w.label;
    const rawValue = latestState[w.key];
    let metricText = typeof rawValue === "string" ? rawValue : fmt(rawValue);
    const valueColor = normalizeHexColor(w.value_color);

    if (w.key === "polar_percent") {
      metricText = fmt(latestState[w.key], 0);
    }

    if (w.key === "vmg_percent") {
      metricText = fmt(latestState[w.key], 0);
    }

    if (w.key === "tbs_kn") {
      metricText = fmt(latestState[w.key], 1);
    }

    if (w.key === "awa") {
      metricText = fmtWindAngle(latestState[w.key], 0);
    }

    if (w.key === "twa") {
      metricText = fmtWindAngle(latestState[w.key], 0);
    }

    if (w.key === "target_twa_deg") {
      metricText = fmt(latestState[w.key], 0);
    }

    if (w.key === "gwd_deg") {
      metricText = fmt(latestState[w.key], 0);
    }

    if (w.key === "target_vmg_kn") {
      metricText = fmt(latestState[w.key], 2);
    }

    if (w.key === "lat" || w.key === "lon") {
      metricText = fmt(latestState[w.key], 5);
    }

    if (w.key === "temp_c") {
      metricText = fmt(latestState[w.key], 0);
    }

    return { title, metric: metricText, sub: "", valueColor };
  }

  if (w.type === "text") {
    const frames = latestState.frames_seen || {};
    const text = Object.entries(frames).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([k, v]) => `${k}:${v}`).join("  ") || "-";
    return { title: "Frame Health", metric: text, sub: "Top frame counters", valueColor: normalizeHexColor(w.value_color) };
  }

  if (w.type === "trend") {
    const metric = w.key === "trend_polar" ? "polar_percent" : "bsp";
    return { title: w.label, trendSvg: drawTrend(metric), sub: `Latest: ${fmt(latestState[metric])}` };
  }

  return null;
}

function drawTrend(series, width = 300, height = 75) {
  const values = trend.slice(-30).map((d) => d[series]).filter((v) => v !== null && v !== undefined);
  if (!values.length) return "";
  const min = Math.min(...values);
  const max = Math.max(...values);
  const spread = Math.max(max - min, 0.001);
  const points = values.map((v, i) => {
    const x = (i / Math.max(values.length - 1, 1)) * width;
    const y = height - ((v - min) / spread) * (height - 8) - 4;
    return `${x},${y}`;
  }).join(" ");
  return `<svg class="spark" viewBox="0 0 ${width} ${height}"><polyline fill="none" stroke="#0ea5a6" stroke-width="3" points="${points}" /></svg>`;
}

function renderDashboard() {
  let activeWidgets;
  if (isPhonePortraitClean()) {
    activeWidgets = phoneRows.map((key) => getWidgetByKey(key)).filter(Boolean);
  } else {
    activeWidgets = widgets.filter((w) => w.enabled);
  }

  const signature = `${isPhonePortraitClean() ? "phone" : "full"}|${activeWidgets.map((w) => w.key).join("|")}`;

  if (signature !== layoutSignature || dashboard.children.length !== activeWidgets.length) {
    dashboard.innerHTML = "";
    activeWidgets.forEach((w) => {
      const card = document.createElement("article");
      card.className = "card";
      card.dataset.key = w.key;
      dashboard.appendChild(card);
    });
    layoutSignature = signature;
  }

  applyDashboardLayoutStyles();

  activeWidgets.forEach((w, idx) => {
    const card = dashboard.children[idx];
    const model = renderWidgetCard(w);
    if (!card || !model) return;

    if (model.trendSvg !== undefined) {
      card.innerHTML = `<h3>${model.title}</h3>${model.trendSvg}<div class="sub">${model.sub}</div>`;
    } else {
      const metricStyle = model.valueColor ? ` style="color:${model.valueColor}"` : "";
      card.innerHTML = `<h3>${model.title}</h3><div class="metric"${metricStyle}>${model.metric}</div><div class="sub">${model.sub || ""}</div>`;
    }
  });
}

function renderPhoneRowSelectors() {
  const selectors = [phoneRow1, phoneRow2, phoneRow3, phoneRow4];
  const options = widgets.map((w) => ({ value: w.key, label: w.label }));
  const rowCount = normalizePhoneRowCount(phoneRows.length > 0 ? phoneRows.length : (phoneRowCountInput ? phoneRowCountInput.value : 3));
  phoneRows = normalizePhoneRows(phoneRows, rowCount);

  if (phoneRowCountInput) {
    phoneRowCountInput.value = String(rowCount);
    const onRowCountSelect = () => {
      const nextCount = normalizePhoneRowCount(phoneRowCountInput.value);
      if (nextCount === phoneRows.length) return;
      phoneRows = normalizePhoneRows(phoneRows, nextCount);
      renderPhoneRowSelectors();
      renderDashboard();
      scheduleProfileAutosave();
    };
    phoneRowCountInput.oninput = onRowCountSelect;
    phoneRowCountInput.onchange = onRowCountSelect;
  }

  selectors.forEach((select, idx) => {
    if (!select) return;
    const wrap = select.closest("label");
    if (wrap) {
      wrap.style.display = idx < rowCount ? "flex" : "none";
    }

    if (idx >= rowCount) {
      return;
    }

    select.innerHTML = "";
    options.forEach((optData) => {
      const opt = document.createElement("option");
      opt.value = optData.value;
      opt.textContent = optData.label;
      select.appendChild(opt);
    });

    const selectedKey = phoneRows[idx] || options[0]?.value;
    if (selectedKey) {
      select.value = selectedKey;
    }

    const onRowWidgetSelect = () => {
      if (phoneRows[idx] === select.value) return;
      phoneRows[idx] = select.value;
      renderDashboard();
      scheduleProfileAutosave();
    };
    select.oninput = onRowWidgetSelect;
    select.onchange = onRowWidgetSelect;
  });
}

function renderWidgetConfig() {
  widgetConfig.innerHTML = "";
  widgets.forEach((w, idx) => {
    const row = document.getElementById("widgetRowTemplate").content.firstElementChild.cloneNode(true);
    const checkbox = row.querySelector(".widget-enabled");
    checkbox.checked = w.enabled;
    checkbox.addEventListener("change", () => {
      widgets[idx].enabled = checkbox.checked;
      renderDashboard();
      scheduleProfileAutosave();
    });
    row.querySelector(".widget-label").textContent = w.label;
    const colorPicker = row.querySelector(".widget-color");
    if (colorPicker) {
      colorPicker.value = normalizeHexColor(w.value_color) || "#0369a1";
      colorPicker.addEventListener("input", () => {
        widgets[idx].value_color = normalizeHexColor(colorPicker.value);
        renderDashboard();
      });
      colorPicker.addEventListener("change", () => {
        widgets[idx].value_color = normalizeHexColor(colorPicker.value);
        renderDashboard();
        scheduleProfileAutosave();
      });
    }
    row.querySelector(".up").addEventListener("click", () => moveWidget(idx, -1));
    row.querySelector(".down").addEventListener("click", () => moveWidget(idx, 1));
    widgetConfig.appendChild(row);
  });
}

function moveWidget(idx, delta) {
  const next = idx + delta;
  if (next < 0 || next >= widgets.length) return;
  const copy = [...widgets];
  [copy[idx], copy[next]] = [copy[next], copy[idx]];
  widgets = copy;
  renderWidgetConfig();
  renderDashboard();
  scheduleProfileAutosave();
}

async function loadProfiles(preferredId = "") {
  const res = await fetch("/api/profiles");
  const data = await res.json();
  profileSelect.innerHTML = "";
  data.forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = p.name;
    profileSelect.appendChild(opt);
  });

  if (!data.length) {
    currentProfileId = "";
    currentProfileUpdatedAt = "";
    dashboardLayout = { ...defaultDashboardLayout };
    profileRuntimeConfig = { ...defaultRuntimeConfig };
    profileAppearanceConfig = { ...defaultAppearanceConfig };
    clearRuntimeInputsDirty();
    syncRuntimeInputsFromState(profileRuntimeConfig);
    if (themeModeInput) {
      themeModeInput.value = profileAppearanceConfig.theme_mode;
    }
    applyThemeMode(profileAppearanceConfig.theme_mode);
    renderLayoutControls();
    renderDashboard();
    return;
  }

  let resolvedPreferredId = preferredId;
  if (!resolvedPreferredId) {
    resolvedPreferredId = await getActiveProfileId();
  }

  const selectedId = resolvedPreferredId && data.some((p) => p.id === resolvedPreferredId)
    ? resolvedPreferredId
    : data[0].id;
  profileSelect.value = selectedId;
  await applyProfile(selectedId, false);

  if (!showControls && !profileSyncTimer) {
    profileSyncTimer = window.setInterval(() => {
      syncProfileIfChanged().catch(() => {});
    }, 2000);
  }
}

async function applyProfile(id, persistSelection = true) {
  const res = await fetch(`/api/profiles/${id}`);
  const profile = await res.json();

  if (profile && profile.runtime_config && profile.runtime_config.polar_file) {
    await loadPolarFiles(String(profile.runtime_config.polar_file));
  }

  applyProfileData(profile);
  currentProfileId = id;

  try {
    const response = await postRuntimeConfig(profileRuntimeConfig);
    if (response.ok) {
      const payload = await response.json();
      if (payload && payload.state) {
        syncRuntimeInputsFromState(payload.state);
      }
    }
  } catch {
    // Leave local control values intact if runtime update endpoint is unavailable.
  }

  if (persistSelection) {
    await setActiveProfileId(id);
  }
}

async function saveProfile() {
  const payload = getProfilePayload();

  const id = profileSelect.value;
  try {
    if (!id) {
      const created = await fetch("/api/profiles", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (!created.ok) {
        const detail = await parseErrorResponse(created);
        showToast(`Profile create failed: ${detail}`, "err");
        return;
      }

      const newProfile = await created.json();
      await loadProfiles(newProfile.id);
      profileSelect.value = newProfile.id;
      currentProfileId = newProfile.id;
      currentProfileUpdatedAt = newProfile.updated_at || currentProfileUpdatedAt;
      showToast(`Profile created: ${payload.name}`, "ok");
      return;
    }

    const updated = await fetch(`/api/profiles/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    if (!updated.ok) {
      const detail = await parseErrorResponse(updated);
      showToast(`Profile save failed: ${detail}`, "err");
      return;
    }

    const updatedProfile = await updated.json();
    await loadProfiles(id);
    profileSelect.value = id;
    currentProfileId = id;
    currentProfileUpdatedAt = updatedProfile.updated_at || currentProfileUpdatedAt;
    showToast(`Profile saved: ${payload.name}`, "ok");
  } catch {
    showToast("Profile save failed: network error", "err");
  }
}

async function deleteProfile() {
  const id = profileSelect.value;
  if (!id) return;
  try {
    const response = await fetch(`/api/profiles/${id}`, { method: "DELETE" });
    if (!response.ok) {
      const detail = await parseErrorResponse(response);
      showToast(`Profile delete failed: ${detail}`, "err");
      return;
    }

    await loadProfiles();
    showToast("Profile deleted", "ok");
  } catch {
    showToast("Profile delete failed: network error", "err");
  }
}

async function applyRuntimeConfig() {
  const runtimeConfig = collectRuntimeConfigFromInputs();
  const polarFile = runtimeConfig.polar_file;
  const speedSource = runtimeConfig.speed_source;
  const updateRate = runtimeConfig.update_rate;
  const orcTnFactor = runtimeConfig.orc_tn_factor;
  const dampingEnabled = runtimeConfig.damping_enabled;
  const dampingTau = runtimeConfig.damping_tau_s;
  const gpsSyncEnabled = runtimeConfig.gps_time_sync_enabled;
  const gpsSyncUseSudo = runtimeConfig.gps_time_sync_use_sudo;
  const gpsSyncMethod = runtimeConfig.gps_time_sync_method;
  const gpsSyncThreshold = runtimeConfig.gps_time_sync_threshold_s;
  const gpsSyncCooldown = runtimeConfig.gps_time_sync_cooldown_s;
  const autoLoggingEnabled = runtimeConfig.auto_logging_enabled;

  try {
    const response = await postRuntimeConfig(runtimeConfig);
    if (!response.ok) {
      const detail = await parseErrorResponse(response);
      showToast(`Runtime update failed: ${detail}`, "err");
      return;
    }

    const payload = await response.json();
    profileRuntimeConfig = normalizeRuntimeConfig(runtimeConfig);
    clearRuntimeInputsDirty();
    if (payload && payload.state) {
      syncRuntimeInputsFromState(payload.state);
    }

    if (showControls && profileSelect.value) {
      scheduleProfileAutosave();
    }

    showToast(
      `Runtime updated: ${polarFile || "(default)"}, ${speedSource.toUpperCase()} @ ${updateRate} Hz, ORC TN ${orcTnFactor}, PT2 ${dampingEnabled ? `on (${dampingTau}s)` : "off"}, GPS sync ${gpsSyncEnabled ? `on (${gpsSyncMethod}, sudo ${gpsSyncUseSudo ? "on" : "off"}, ${gpsSyncThreshold}s/${gpsSyncCooldown}s)` : "off"}, Auto log ${autoLoggingEnabled ? "on" : "off"}`,
      "ok"
    );
  } catch {
    showToast("Runtime update failed: network error", "err");
  }
}

async function refreshLoggingStatus() {
  if (!logStatus) return;
  try {
    const res = await fetch("/api/logging");
    const data = await res.json();
    const modeText = data.mode === "cycle" ? "cycle" : `fixed ${data.log_rate} Hz`;
    const autoArmed = Boolean(data.auto_logging_enabled);
    const autoSession = Boolean(data.auto_logging_active_session);
    if (data.enabled) {
      logStatus.textContent = autoSession ? `Logging: ON (${modeText}, auto)` : `Logging: ON (${modeText})`;
    } else {
      logStatus.textContent = autoArmed ? "Logging: OFF (auto armed)" : "Logging: OFF";
    }
    if (data.path && logFileNameInput) {
      logFileNameInput.value = data.path;
    }
    if (Array.isArray(data.available_log_fields) && data.available_log_fields.length) {
      availableLogFields = data.available_log_fields.map((item) => String(item || "").trim()).filter(Boolean);
    }
    const desired = profileRuntimeConfig.log_fields && profileRuntimeConfig.log_fields.length
      ? profileRuntimeConfig.log_fields
      : data.log_fields;
    renderLogFieldSelector(normalizeLogFields(desired));
  } catch {
    logStatus.textContent = "Logging: unavailable";
  }
}

async function startLoggingFromUi() {
  if (!logFileNameInput) return;
  const fileName = logFileNameInput.value.trim();
  if (!fileName) {
    if (logStatus) logStatus.textContent = "Logging: file name required";
    showToast("Logging start failed: file name required", "err");
    return;
  }

  try {
    const selectedLogFields = collectSelectedLogFieldsFromUi();
    profileRuntimeConfig = normalizeRuntimeConfig({ ...profileRuntimeConfig, log_fields: selectedLogFields });
    const response = await fetch("/api/logging/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_name: fileName, log_fields: selectedLogFields })
    });

    if (!response.ok) {
      const detail = await parseErrorResponse(response);
      showToast(`Logging start failed: ${detail}`, "err");
      return;
    }

    await refreshLoggingStatus();
    if (showControls && profileSelect.value) {
      scheduleProfileAutosave();
    }
    showToast(`Logging started: ${fileName}`, "ok");
  } catch {
    showToast("Logging start failed: network error", "err");
  }
}

async function stopLoggingFromUi() {
  try {
    const response = await fetch("/api/logging/stop", { method: "POST" });
    if (!response.ok) {
      const detail = await parseErrorResponse(response);
      showToast(`Logging stop failed: ${detail}`, "err");
      return;
    }

    await refreshLoggingStatus();
    showToast("Logging stopped", "ok");
  } catch {
    showToast("Logging stop failed: network error", "err");
  }
}

function connectWs() {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${scheme}://${window.location.host}/ws/live`);

  ws.onopen = () => { connLabel.textContent = "Connected"; };
  ws.onclose = () => {
    connLabel.textContent = "Disconnected, retrying...";
    setTimeout(connectWs, 1200);
  };
  ws.onerror = () => {
    connLabel.textContent = "Socket error";
  };

  ws.onmessage = (event) => {
    latestState = JSON.parse(event.data);
    syncRuntimeInputsFromState(latestState);

    const health = String(latestState.serial_health || "ok");
    const secs = latestState.seconds_since_valid_frame;
    if (health === "ok") {
      connLabel.textContent = "Connected";
    } else if (health === "stale") {
      connLabel.textContent = `Connected (stale ${secs ?? "?"}s)`;
    } else if (health === "warming") {
      connLabel.textContent = "Connected (warming)";
    } else if (health === "waiting") {
      connLabel.textContent = "Connected (waiting stream)";
    } else {
      connLabel.textContent = `Connected (${health})`;
    }

    renderConnectionDiagnostics(latestState);
    renderMaxValuesPanel(latestState);

    trend.push(latestState);
    if (trend.length > 240) trend = trend.slice(-240);
    renderDashboard();
  };
}

document.getElementById("loadProfile").addEventListener("click", async () => {
  const id = profileSelect.value;
  if (id) await applyProfile(id, true);
});

if (profileSelect) {
  profileSelect.addEventListener("change", async () => {
    const id = profileSelect.value;
    if (id) {
      await applyProfile(id, true);
    }
  });
}

document.getElementById("newProfile").addEventListener("click", () => {
  profileSelect.value = "";
  profileName.value = "";
  widgets = structuredClone(defaultWidgets);
  phoneRows = ["tws", "twa", "tbs_kn"];
  if (phoneRowCountInput) {
    phoneRowCountInput.value = "3";
  }
  dashboardLayout = { ...defaultDashboardLayout };
  profileRuntimeConfig = {
    ...defaultRuntimeConfig,
    polar_file: polarFileInput ? polarFileInput.value : ""
  };
  profileAppearanceConfig = { ...defaultAppearanceConfig };
  if (themeModeInput) {
    themeModeInput.value = profileAppearanceConfig.theme_mode;
  }
  applyThemeMode(profileAppearanceConfig.theme_mode);
  clearRuntimeInputsDirty();
  syncRuntimeInputsFromState(profileRuntimeConfig);
  currentProfileId = "";
  currentProfileUpdatedAt = "";
  renderWidgetConfig();
  renderPhoneRowSelectors();
  renderLayoutControls();
  renderDashboard();
});

document.getElementById("saveProfile").addEventListener("click", saveProfile);
document.getElementById("deleteProfile").addEventListener("click", deleteProfile);
document.getElementById("applyRuntime").addEventListener("click", applyRuntimeConfig);
if (logStartBtn) logStartBtn.addEventListener("click", startLoggingFromUi);
if (logStopBtn) logStopBtn.addEventListener("click", stopLoggingFromUi);
if (logFieldsSelectAllBtn) {
  logFieldsSelectAllBtn.addEventListener("click", () => {
    setAllLogFieldCheckboxes(true);
    if (showControls && profileSelect.value) {
      scheduleProfileAutosave();
    }
  });
}
if (logFieldsClearAllBtn) {
  logFieldsClearAllBtn.addEventListener("click", () => {
    setAllLogFieldCheckboxes(false);
    if (showControls && profileSelect.value) {
      scheduleProfileAutosave();
    }
  });
}
if (maxValuesResetRamBtn) {
  maxValuesResetRamBtn.addEventListener("click", () => {
    resetMaxValues("ram").catch(() => {});
  });
}
if (maxValuesResetPersistentBtn) {
  maxValuesResetPersistentBtn.addEventListener("click", () => {
    resetMaxValues("persistent").catch(() => {});
  });
}

[polarFileInput, speedSourceInput, updateRateInput, orcTnFactorInput, dampingEnabledInput, dampingTauInput, gpsTimeSyncEnabledInput, gpsTimeSyncUseSudoInput, gpsTimeSyncMethodInput, gpsTimeSyncThresholdInput, gpsTimeSyncCooldownInput, autoLoggingEnabledInput].forEach((el) => {
  if (!el) return;
  el.addEventListener("input", markRuntimeInputsDirty);
  el.addEventListener("change", markRuntimeInputsDirty);
  el.addEventListener("focus", markRuntimeInputsDirty);
});

[dampingFactorTbsInput, dampingFactorPolarInput, dampingFactorActualVmgInput, dampingFactorTargetTwaInput, dampingFactorTargetSpeedInput, dampingFactorTargetVmgInput].forEach((el) => {
  if (!el) return;
  el.addEventListener("input", markRuntimeInputsDirty);
  el.addEventListener("change", markRuntimeInputsDirty);
  el.addEventListener("focus", markRuntimeInputsDirty);
});

if (themeModeInput) {
  themeModeInput.addEventListener("change", () => {
    profileAppearanceConfig = normalizeAppearanceConfig({ theme_mode: themeModeInput.value });
    applyThemeMode(profileAppearanceConfig.theme_mode);
    saveThemeModeToStorage(profileAppearanceConfig.theme_mode);
    scheduleProfileAutosave();
    renderDashboard();
  });
}

applyThemeMode(loadThemeModeFromStorage());

renderWidgetConfig();
renderPhoneRowSelectors();
renderLayoutControls();
renderDashboard();
renderConnectionDiagnostics({});
renderMaxValuesPanel({});
loadPolarFiles().then(() => loadProfiles()).catch(() => {});
refreshLoggingStatus().catch(() => {});
refreshMaxValuesStatus().catch(() => {});
connectWs();

window.addEventListener("resize", () => {
  renderDashboard();
});
