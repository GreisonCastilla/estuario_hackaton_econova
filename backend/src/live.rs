//! Capa en vivo (SIMULACIÓN): salud, paradas, latidos de dispositivos y cascada en memoria.
//!
//! No toca los resultados del pipeline: P0/P1/P2, KPIs y recomendaciones siguen siendo los de
//! `results/`. Parte de `assets/index.json` (equipo → material, `s`/`S` de P2, stock y posición al
//! cierre) y, cuando un equipo se para por daño, consume una unidad de su repuesto y recalcula solo
//! la acción de compra con los `s`/`S` del batch. El grafo de cascada (`live/cascade.json`) está
//! declarado a mano y rotulado HIPOTÉTICO.

use std::collections::{BTreeMap, BTreeSet, HashMap, VecDeque};
use std::sync::RwLock;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use tokio::sync::watch;

use crate::error::AppError;
use crate::state::Results;

/// Sin latido durante este tiempo, el dispositivo pasa a `offline` (3 latidos de 2 s perdidos).
pub const OFFLINE_AFTER_MS: u64 = 6_000;
/// Latidos seguidos durante este tiempo devuelven el dispositivo a `online`.
pub const RECOVER_AFTER_MS: u64 = 4_000;
/// Salud bajo la cual el equipo pasa a `degraded`.
pub const DEGRADED_BELOW: f64 = 70.0;
/// Salud bajo la cual el frontend dispara la alerta crítica.
pub const ALERT_BELOW: f64 = 50.0;
const MAX_EVENTS: usize = 100;
const EVENTS_IN_SNAPSHOT: usize = 30;

/// Milisegundos desde 1970 (0 si el reloj del sistema es anterior).
pub fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| u64::try_from(d.as_millis()).unwrap_or(u64::MAX))
        .unwrap_or(0)
}

/// Estado operativo de un equipo.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum AssetStatus {
    Running,
    Degraded,
    Stopped,
}

/// Por qué está parado o degradado un equipo.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Cause {
    /// Daño aplicado a mano (teléfono o botón de la ESP32).
    Damage,
    /// El dispositivo asociado dejó de enviar latidos.
    CommunicationLoss,
    /// Arrastrado por un equipo aguas arriba en el grafo HIPOTÉTICO.
    Cascade,
}

/// Estado de un dispositivo (ESP32).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DeviceStatus {
    Online,
    Offline,
    Recovering,
}

/// Tipo de arista del grafo de cascada.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EdgeKind {
    /// El equipo aguas abajo se para.
    Hard,
    /// La salud aguas abajo baja `factor × (100 − salud del origen)`.
    Soft,
}

/// Arista del grafo de cascada (`live/cascade.json`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Edge {
    pub from: String,
    pub to: String,
    #[serde(rename = "type")]
    pub kind: EdgeKind,
    pub factor: f64,
    pub reason: String,
}

#[derive(Debug, Deserialize)]
struct CascadeDoc {
    note: Option<String>,
    edges: Vec<Edge>,
}

// ---------- Semillas desde results/ ----------

#[derive(Debug, Deserialize)]
struct LeadTimeSeed {
    p50_days: Option<f64>,
}

#[derive(Debug, Deserialize)]
struct PolicySeed {
    action: Option<String>,
    s: Option<f64>,
    #[serde(rename = "S")]
    big_s: Option<f64>,
    position: Option<f64>,
    suggested_qty: Option<f64>,
}

#[derive(Debug, Deserialize)]
struct RecommendationSeed {
    #[serde(rename = "P2")]
    p2: Option<PolicySeed>,
}

#[derive(Debug, Deserialize)]
struct AssetSeed {
    equipment_id: String,
    equipment_type: Option<String>,
    class: String,
    material_id: String,
    material_description: String,
    unit: String,
    supplier_id: Option<String>,
    lead_time: Option<LeadTimeSeed>,
    stock_last: Option<f64>,
    recommendation: Option<RecommendationSeed>,
}

#[derive(Debug, Deserialize)]
struct SupplierOptionSeed {
    supplier_id: String,
    lead_time_p50_days: Option<f64>,
}

#[derive(Debug, Deserialize)]
struct MaterialSuppliersSeed {
    alternatives: Vec<SupplierOptionSeed>,
}

// ---------- Estado ----------

/// Proveedor alternativo más rápido que el habitual (HIPOTÉTICO: ya surtió la misma familia).
#[derive(Debug, Clone, Serialize)]
pub struct Fallback {
    pub supplier_id: String,
    pub lead_time_p50_days: f64,
    pub label: &'static str,
}

/// Repuesto del equipo: stock del cierre del Excel menos lo consumido en la simulación.
#[derive(Debug, Clone, Serialize)]
pub struct SpareLive {
    pub material_id: String,
    pub description: String,
    pub unit: String,
    pub supplier_id: Option<String>,
    /// Stock físico al cierre de nov 2026 (OBSERVADO).
    pub stock_initial: Option<f64>,
    /// Stock tras los consumos simulados (nunca negativo).
    pub stock: Option<f64>,
    /// Unidades que faltaron: consumo sin stock.
    pub shortage: f64,
    /// Posición (stock + OC abiertas) tras los consumos.
    pub position: Option<f64>,
    /// Unidades consumidas por paradas simuladas.
    pub consumed: f64,
    pub s: Option<f64>,
    #[serde(rename = "S")]
    pub big_s: Option<f64>,
    /// Acción del batch P2 al 01/12/2026 (PREDICCIÓN).
    pub batch_action: Option<String>,
    /// Acción recalculada con los mismos `s`/`S` tras el consumo.
    pub action: Option<String>,
    pub suggested_qty: Option<f64>,
    /// Días hasta tener el repuesto: 0 si hay stock; si no, el lead time P50 del habitual.
    pub eta_days: Option<f64>,
    pub lead_time_p50_days: Option<f64>,
    pub fallback: Option<Fallback>,
    pub note: Option<String>,
    #[serde(skip)]
    position_initial: Option<f64>,
    #[serde(skip)]
    batch_suggested: Option<f64>,
}

/// Estado en vivo de un equipo.
#[derive(Debug, Clone, Serialize)]
pub struct LiveAsset {
    pub equipment_id: String,
    pub equipment_type: Option<String>,
    pub class: String,
    /// Salud efectiva 0–100 (propia menos penalización de la cascada).
    pub health: f64,
    /// Salud propia 0–100 (daño aplicado o potenciómetro del dispositivo).
    pub own_health: f64,
    pub status: AssetStatus,
    pub cause: Option<Cause>,
    /// Equipo aguas arriba que lo afecta (cascada).
    pub cascade_from: Option<String>,
    /// Pieza dañada declarada en la petición (texto libre del frontend).
    pub component: Option<String>,
    /// Desde cuándo está parado (ms).
    pub stopped_since_ms: Option<u64>,
    pub device_id: Option<String>,
    pub spare: SpareLive,
    #[serde(skip)]
    own_stopped: bool,
}

/// Dispositivo que envía latidos (ESP32).
#[derive(Debug, Clone, Serialize)]
pub struct Device {
    pub device_id: String,
    pub asset_id: String,
    pub status: DeviceStatus,
    pub last_seen_ms: u64,
    pub rssi: Option<f64>,
    pub uptime_s: Option<f64>,
    #[serde(skip)]
    recovering_since_ms: u64,
}

/// Evento del registro en vivo.
#[derive(Debug, Clone, Serialize)]
pub struct LiveEvent {
    pub seq: u64,
    pub at_ms: u64,
    pub equipment_id: Option<String>,
    pub kind: &'static str,
    pub message: String,
}

/// Petición de daño. Todos los campos son opcionales.
#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DamageRequest {
    pub component: Option<String>,
    /// Fija la salud (0–100).
    pub health: Option<f64>,
    /// Resta a la salud (0–100).
    pub delta: Option<f64>,
    /// Para el equipo.
    pub stop: Option<bool>,
}

/// Latido de un dispositivo.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct HeartbeatRequest {
    pub asset_id: String,
    pub rssi: Option<f64>,
    pub uptime_s: Option<f64>,
    /// Salud leída del dispositivo (por ejemplo un potenciómetro), 0–100.
    pub health: Option<f64>,
    /// Botón físico de falla.
    pub fault: Option<bool>,
}

/// Nodo alcanzado en la cascada desde un equipo.
#[derive(Debug, Clone, Serialize)]
pub struct CascadeNode {
    pub equipment_id: String,
    pub equipment_type: Option<String>,
    pub depth: u32,
    pub via: String,
    #[serde(rename = "type")]
    pub kind: EdgeKind,
    pub factor: f64,
    pub reason: String,
    pub material_id: String,
    pub stock: Option<f64>,
    pub lead_time_p50_days: Option<f64>,
    pub status: AssetStatus,
    pub health: f64,
}

/// Respuesta de `GET /api/live/cascade`.
#[derive(Debug, Serialize)]
pub struct CascadeView {
    pub asset_id: String,
    pub label: &'static str,
    pub note: String,
    pub upstream: Vec<Edge>,
    pub downstream: Vec<CascadeNode>,
}

/// Respuesta de `GET /api/live/assets`.
#[derive(Debug, Serialize)]
pub struct Snapshot<'a> {
    pub version: u64,
    pub label: &'static str,
    pub server_time_ms: u64,
    pub degraded_below: f64,
    pub alert_below: f64,
    pub offline_after_ms: u64,
    pub assets: Vec<&'a LiveAsset>,
    pub devices: Vec<&'a Device>,
    pub events: Vec<&'a LiveEvent>,
}

/// Error de una operación en vivo.
#[derive(Debug, thiserror::Error, PartialEq)]
pub enum LiveError {
    #[error("equipo inexistente: {0}")]
    UnknownAsset(String),
    #[error("'{0}' debe estar entre 0 y 100")]
    OutOfRange(&'static str),
}

impl From<LiveError> for AppError {
    fn from(e: LiveError) -> Self {
        match e {
            LiveError::UnknownAsset(_) => AppError::NotFound(e.to_string()),
            LiveError::OutOfRange(param) => AppError::BadRequest {
                message: e.to_string(),
                details: serde_json::json!({ "param": param, "min": 0, "max": 100 }),
            },
        }
    }
}

/// Estado mutable de la simulación.
#[derive(Debug)]
pub struct LiveState {
    version: u64,
    seq: u64,
    assets: BTreeMap<String, LiveAsset>,
    initial: BTreeMap<String, LiveAsset>,
    devices: BTreeMap<String, Device>,
    events: VecDeque<LiveEvent>,
    edges: Vec<Edge>,
    note: String,
}

fn in_range(param: &'static str, v: f64) -> Result<f64, LiveError> {
    if (0.0..=100.0).contains(&v) {
        Ok(v)
    } else {
        Err(LiveError::OutOfRange(param))
    }
}

impl LiveState {
    /// Construye el estado inicial desde `assets/index.json`, `live/cascade.json` (opcional) y
    /// `materials/{id}/suppliers.json` (opcional, para el proveedor alternativo).
    pub fn from_results(results: &Results) -> Result<Self, AppError> {
        let seeds: Vec<AssetSeed> =
            serde_json::from_value(results.doc("assets/index.json")?.clone())
                .map_err(|e| AppError::Internal(format!("assets/index.json: {e}")))?;
        let (edges, note) = match results.doc("live/cascade.json") {
            Ok(v) => {
                let doc: CascadeDoc = serde_json::from_value(v.clone())
                    .map_err(|e| AppError::Internal(format!("live/cascade.json: {e}")))?;
                (doc.edges, doc.note.unwrap_or_default())
            }
            Err(_) => (
                Vec::new(),
                "Sin grafo de cascada en esta corrida".to_owned(),
            ),
        };
        let mut assets = BTreeMap::new();
        for seed in seeds {
            let alt = results
                .doc(&format!("materials/{}/suppliers.json", seed.material_id))
                .ok()
                .and_then(|v| serde_json::from_value::<MaterialSuppliersSeed>(v.clone()).ok());
            let asset = asset_from_seed(seed, alt);
            assets.insert(asset.equipment_id.clone(), asset);
        }
        Ok(Self::new(assets, edges, note))
    }

    /// Estado a partir de equipos y aristas ya construidos.
    fn new(assets: BTreeMap<String, LiveAsset>, edges: Vec<Edge>, note: String) -> Self {
        Self {
            version: 1,
            seq: 0,
            initial: assets.clone(),
            assets,
            devices: BTreeMap::new(),
            events: VecDeque::new(),
            edges,
            note,
        }
    }

    /// Versión actual (sube con cada cambio).
    pub fn version(&self) -> u64 {
        self.version
    }

    /// Estado de un equipo.
    pub fn asset(&self, id: &str) -> Option<&LiveAsset> {
        self.assets.get(id)
    }

    fn push_event(
        &mut self,
        at_ms: u64,
        equipment_id: Option<&str>,
        kind: &'static str,
        message: String,
    ) {
        self.seq += 1;
        self.events.push_back(LiveEvent {
            seq: self.seq,
            at_ms,
            equipment_id: equipment_id.map(str::to_owned),
            kind,
            message,
        });
        while self.events.len() > MAX_EVENTS {
            self.events.pop_front();
        }
    }

    fn changed(&mut self, now: u64) {
        self.recompute(now);
        self.version += 1;
    }

    /// Aplica un daño. Si el equipo pasa a parado por daño, consume una unidad del repuesto.
    pub fn damage(&mut self, id: &str, req: &DamageRequest, now: u64) -> Result<(), LiveError> {
        let health = req.health.map(|h| in_range("health", h)).transpose()?;
        let delta = req.delta.map(|d| in_range("delta", d)).transpose()?;
        let a = self
            .assets
            .get_mut(id)
            .ok_or_else(|| LiveError::UnknownAsset(id.to_owned()))?;
        if let Some(h) = health {
            a.own_health = h;
        }
        if let Some(d) = delta {
            a.own_health = (a.own_health - d).max(0.0);
        }
        if req.component.is_some() {
            a.component.clone_from(&req.component);
        }
        let stop = req.stop.unwrap_or(false) || a.own_health <= 0.0;
        let newly_stopped = stop && !a.own_stopped;
        if stop {
            a.own_stopped = true;
            if a.own_health > 0.0 && req.health.is_none() && req.delta.is_none() {
                a.own_health = 0.0;
            }
        }
        if newly_stopped {
            consume(&mut a.spare);
        }
        let part = a
            .component
            .as_deref()
            .map(|c| format!(" ({c})"))
            .unwrap_or_default();
        let msg = if newly_stopped {
            format!(
                "Parada por daño{part}; se consume 1 {} de {}",
                a.spare.unit, a.spare.material_id
            )
        } else {
            format!("Daño{part}: salud {:.0}", a.own_health)
        };
        let kind = if newly_stopped { "stop" } else { "damage" };
        self.push_event(now, Some(id), kind, msg);
        self.changed(now);
        Ok(())
    }

    /// Repara el equipo: salud 100 y en marcha. El repuesto consumido no vuelve.
    pub fn repair(&mut self, id: &str, now: u64) -> Result<(), LiveError> {
        let a = self
            .assets
            .get_mut(id)
            .ok_or_else(|| LiveError::UnknownAsset(id.to_owned()))?;
        a.own_health = 100.0;
        a.own_stopped = false;
        a.component = None;
        self.push_event(now, Some(id), "repair", "Reparado".to_owned());
        self.changed(now);
        Ok(())
    }

    /// Vuelve al estado inicial (salud 100, repuestos sin consumir) y olvida los dispositivos.
    pub fn reset(&mut self, now: u64) {
        // Los dispositivos se olvidan: una ESP32 conectada se vuelve a registrar con su próximo latido
        self.assets = self.initial.clone();
        self.devices.clear();
        self.push_event(now, None, "reset", "Simulación reiniciada".to_owned());
        self.changed(now);
    }

    /// Registra un latido. Un dispositivo `offline` pasa a `recovering`.
    pub fn heartbeat(
        &mut self,
        device_id: &str,
        req: &HeartbeatRequest,
        now: u64,
    ) -> Result<(), LiveError> {
        if !self.assets.contains_key(&req.asset_id) {
            return Err(LiveError::UnknownAsset(req.asset_id.clone()));
        }
        let health = req.health.map(|h| in_range("health", h)).transpose()?;
        let mut event: Option<(&'static str, String)> = None;
        match self.devices.get_mut(device_id) {
            Some(d) => {
                d.last_seen_ms = now;
                d.rssi = req.rssi;
                d.uptime_s = req.uptime_s;
                if d.status == DeviceStatus::Offline {
                    d.status = DeviceStatus::Recovering;
                    d.recovering_since_ms = now;
                    event = Some((
                        "device_recovering",
                        format!("{device_id} vuelve a enviar latidos"),
                    ));
                }
                if d.asset_id != req.asset_id {
                    let old = std::mem::replace(&mut d.asset_id, req.asset_id.clone());
                    if let Some(a) = self.assets.get_mut(&old) {
                        a.device_id = None;
                    }
                }
            }
            None => {
                self.devices.insert(
                    device_id.to_owned(),
                    Device {
                        device_id: device_id.to_owned(),
                        asset_id: req.asset_id.clone(),
                        status: DeviceStatus::Online,
                        last_seen_ms: now,
                        rssi: req.rssi,
                        uptime_s: req.uptime_s,
                        recovering_since_ms: 0,
                    },
                );
                event = Some((
                    "device_online",
                    format!("{device_id} conectado a {}", req.asset_id),
                ));
            }
        }
        let mut damage = None;
        if let Some(a) = self.assets.get_mut(&req.asset_id) {
            a.device_id = Some(device_id.to_owned());
            if let Some(h) = health {
                if (a.own_health - h).abs() >= 1.0 && !a.own_stopped {
                    a.own_health = h;
                    event.get_or_insert(("damage", format!("Salud leída por {device_id}: {h:.0}")));
                }
            }
            if req.fault == Some(true) && !a.own_stopped {
                damage = Some(DamageRequest {
                    component: None,
                    health: None,
                    delta: None,
                    stop: Some(true),
                });
            }
        }
        if let Some(d) = damage {
            if let Some((kind, msg)) = event.take() {
                self.push_event(now, Some(&req.asset_id), kind, msg);
            }
            return self.damage(&req.asset_id, &d, now);
        }
        if let Some((kind, msg)) = event {
            self.push_event(now, Some(&req.asset_id), kind, msg);
            self.changed(now);
        }
        Ok(())
    }

    /// Perro guardián: marca `offline` a los dispositivos sin latido y promueve los que se recuperan.
    /// Devuelve `true` si algo cambió.
    pub fn tick(&mut self, now: u64) -> bool {
        let mut events = Vec::new();
        for d in self.devices.values_mut() {
            let silent = now.saturating_sub(d.last_seen_ms);
            match d.status {
                DeviceStatus::Online | DeviceStatus::Recovering if silent > OFFLINE_AFTER_MS => {
                    d.status = DeviceStatus::Offline;
                    events.push((
                        d.asset_id.clone(),
                        "device_offline",
                        format!(
                            "{} sin latido hace {:.0} s: pérdida de comunicación",
                            d.device_id,
                            silent as f64 / 1000.0
                        ),
                    ));
                }
                DeviceStatus::Recovering
                    if now.saturating_sub(d.recovering_since_ms) >= RECOVER_AFTER_MS =>
                {
                    d.status = DeviceStatus::Online;
                    events.push((
                        d.asset_id.clone(),
                        "device_online",
                        format!("{} en línea", d.device_id),
                    ));
                }
                _ => {}
            }
        }
        let changed = !events.is_empty();
        for (asset, kind, msg) in events {
            self.push_event(now, Some(&asset), kind, msg);
        }
        if changed {
            self.changed(now);
        }
        changed
    }

    /// Recalcula salud y estado efectivos: daño propio, pérdida de comunicación y cascada.
    fn recompute(&mut self, now: u64) {
        let comm_lost: BTreeSet<String> = self
            .devices
            .values()
            .filter(|d| d.status != DeviceStatus::Online)
            .map(|d| d.asset_id.clone())
            .collect();
        // 1) causas propias
        let mut stopped: HashMap<String, (Cause, Option<String>)> = HashMap::new();
        for a in self.assets.values() {
            if a.own_stopped {
                stopped.insert(a.equipment_id.clone(), (Cause::Damage, None));
            } else if comm_lost.contains(&a.equipment_id) {
                stopped.insert(a.equipment_id.clone(), (Cause::CommunicationLoss, None));
            }
        }
        // 2) paradas arrastradas por aristas hard (BFS)
        let mut queue: VecDeque<(String, String)> =
            stopped.keys().map(|k| (k.clone(), k.clone())).collect();
        while let Some((node, root)) = queue.pop_front() {
            for e in self
                .edges
                .iter()
                .filter(|e| e.from == node && e.kind == EdgeKind::Hard)
            {
                if !stopped.contains_key(&e.to) && self.assets.contains_key(&e.to) {
                    stopped.insert(e.to.clone(), (Cause::Cascade, Some(root.clone())));
                    queue.push_back((e.to.clone(), root.clone()));
                }
            }
        }
        // 3) penalización de aristas soft desde equipos parados o con salud propia baja
        let origin_health = |id: &str, assets: &BTreeMap<String, LiveAsset>| -> f64 {
            if stopped.contains_key(id) {
                0.0
            } else {
                assets.get(id).map_or(100.0, |a| a.own_health)
            }
        };
        let mut penalty: HashMap<String, (f64, String)> = HashMap::new();
        for e in self.edges.iter().filter(|e| e.kind == EdgeKind::Soft) {
            let h = origin_health(&e.from, &self.assets);
            if h < 100.0 {
                let p = e.factor * (100.0 - h);
                let entry = penalty.entry(e.to.clone()).or_insert((0.0, e.from.clone()));
                entry.0 += p;
            }
        }
        for a in self.assets.values_mut() {
            let (pen, from) = penalty
                .get(&a.equipment_id)
                .map_or((0.0, None), |(p, f)| (*p, Some(f.clone())));
            let was_stopped = a.status == AssetStatus::Stopped;
            match stopped.get(&a.equipment_id) {
                Some((cause, root)) => {
                    a.status = AssetStatus::Stopped;
                    a.cause = Some(*cause);
                    a.cascade_from.clone_from(root);
                    a.health = if *cause == Cause::Damage {
                        0.0
                    } else {
                        (a.own_health - pen).clamp(0.0, 100.0)
                    };
                    if !was_stopped || a.stopped_since_ms.is_none() {
                        a.stopped_since_ms = Some(now);
                    }
                }
                None => {
                    a.health = (a.own_health - pen).clamp(0.0, 100.0);
                    a.stopped_since_ms = None;
                    if a.health < DEGRADED_BELOW {
                        a.status = AssetStatus::Degraded;
                        a.cause = Some(if a.own_health < DEGRADED_BELOW {
                            Cause::Damage
                        } else {
                            Cause::Cascade
                        });
                        a.cascade_from = if a.own_health < DEGRADED_BELOW {
                            None
                        } else {
                            from
                        };
                    } else {
                        a.status = AssetStatus::Running;
                        a.cause = None;
                        a.cascade_from = if pen > 0.0 { from } else { None };
                    }
                }
            }
        }
    }

    /// Equipos aguas abajo de `id` (BFS sobre todo el grafo) y las aristas que llegan a él.
    pub fn cascade(&self, id: &str) -> Result<CascadeView, LiveError> {
        if !self.assets.contains_key(id) {
            return Err(LiveError::UnknownAsset(id.to_owned()));
        }
        let upstream = self.edges.iter().filter(|e| e.to == id).cloned().collect();
        let mut seen: BTreeSet<&str> = BTreeSet::from([id]);
        let mut queue: VecDeque<(&str, u32)> = VecDeque::from([(id, 0)]);
        let mut downstream = Vec::new();
        while let Some((node, depth)) = queue.pop_front() {
            for e in self.edges.iter().filter(|e| e.from == node) {
                if !seen.insert(e.to.as_str()) {
                    continue;
                }
                let Some(a) = self.assets.get(&e.to) else {
                    continue;
                };
                downstream.push(CascadeNode {
                    equipment_id: e.to.clone(),
                    equipment_type: a.equipment_type.clone(),
                    depth: depth + 1,
                    via: e.from.clone(),
                    kind: e.kind,
                    factor: e.factor,
                    reason: e.reason.clone(),
                    material_id: a.spare.material_id.clone(),
                    stock: a.spare.stock,
                    lead_time_p50_days: a.spare.lead_time_p50_days,
                    status: a.status,
                    health: a.health,
                });
                queue.push_back((e.to.as_str(), depth + 1));
            }
        }
        Ok(CascadeView {
            asset_id: id.to_owned(),
            label: "HIPOTÉTICO",
            note: self.note.clone(),
            upstream,
            downstream,
        })
    }

    /// Vista completa para el frontend.
    pub fn snapshot(&self, now: u64) -> Snapshot<'_> {
        Snapshot {
            version: self.version,
            label: "SIMULACIÓN",
            server_time_ms: now,
            degraded_below: DEGRADED_BELOW,
            alert_below: ALERT_BELOW,
            offline_after_ms: OFFLINE_AFTER_MS,
            assets: self.assets.values().collect(),
            devices: self.devices.values().collect(),
            events: self.events.iter().rev().take(EVENTS_IN_SNAPSHOT).collect(),
        }
    }
}

fn asset_from_seed(seed: AssetSeed, alt: Option<MaterialSuppliersSeed>) -> LiveAsset {
    let p2 = seed.recommendation.and_then(|r| r.p2);
    let lt = seed.lead_time.and_then(|l| l.p50_days);
    let fallback = alt.and_then(|m| {
        m.alternatives
            .into_iter()
            .filter_map(|o| o.lead_time_p50_days.map(|d| (o.supplier_id, d)))
            .filter(|(_, d)| lt.is_none_or(|h| *d < h))
            .min_by(|a, b| a.1.total_cmp(&b.1))
            .map(|(supplier_id, d)| Fallback {
                supplier_id,
                lead_time_p50_days: d,
                label: "HIPOTÉTICO",
            })
    });
    let spare = SpareLive {
        material_id: seed.material_id,
        description: seed.material_description,
        unit: seed.unit,
        supplier_id: seed.supplier_id,
        stock_initial: seed.stock_last,
        stock: seed.stock_last,
        shortage: 0.0,
        position: p2.as_ref().and_then(|p| p.position),
        consumed: 0.0,
        s: p2.as_ref().and_then(|p| p.s),
        big_s: p2.as_ref().and_then(|p| p.big_s),
        batch_action: p2.as_ref().and_then(|p| p.action.clone()),
        action: p2.as_ref().and_then(|p| p.action.clone()),
        suggested_qty: p2.as_ref().and_then(|p| p.suggested_qty),
        eta_days: None,
        lead_time_p50_days: lt,
        fallback,
        note: None,
        position_initial: p2.as_ref().and_then(|p| p.position),
        batch_suggested: p2.as_ref().and_then(|p| p.suggested_qty),
    };
    LiveAsset {
        equipment_id: seed.equipment_id,
        equipment_type: seed.equipment_type,
        class: seed.class,
        health: 100.0,
        own_health: 100.0,
        status: AssetStatus::Running,
        cause: None,
        cascade_from: None,
        component: None,
        stopped_since_ms: None,
        device_id: None,
        spare,
        own_stopped: false,
    }
}

/// Consume una unidad y recalcula la acción con los `s`/`S` del batch (no el modelo).
fn consume(sp: &mut SpareLive) {
    sp.consumed += 1.0;
    let available_before = sp.stock.unwrap_or(0.0);
    if available_before >= 1.0 {
        sp.stock = Some(available_before - 1.0);
        sp.eta_days = Some(0.0);
    } else {
        sp.stock = sp.stock.map(|_| 0.0);
        sp.shortage += 1.0;
        sp.eta_days = sp.lead_time_p50_days;
    }
    sp.position = sp.position_initial.map(|p| p - sp.consumed);
    match (sp.s, sp.big_s, sp.position) {
        (Some(s), Some(big_s), Some(pos)) => {
            if pos <= s {
                sp.action = Some("order".to_owned());
                sp.suggested_qty = Some((big_s - pos).max(0.0));
                sp.note = Some(format!(
                    "Posición {pos:.0} ≤ s ({s:.0}) tras el consumo: pedir hasta S ({big_s:.0})"
                ));
            } else if sp.stock.is_some_and(|st| st > big_s) {
                sp.action = Some("reduce".to_owned());
                sp.suggested_qty = sp.stock.map(|st| st - big_s);
                sp.note = Some(format!("Stock sigue sobre S ({big_s:.0}) tras el consumo"));
            } else {
                sp.action = Some("none".to_owned());
                sp.suggested_qty = None;
                sp.note = Some(format!(
                    "Posición {pos:.0} sigue sobre s ({s:.0}): no hace falta pedir"
                ));
            }
        }
        _ => {
            sp.action.clone_from(&sp.batch_action);
            sp.suggested_qty = sp.batch_suggested;
            sp.note = Some(
                "Sin punto de pedido automático (clase D/E o material sin historia): solicitar compra puntual si hace falta"
                    .to_owned(),
            );
        }
    }
}

/// Estado compartido de la capa en vivo con aviso de cambios para las consultas en espera.
#[derive(Debug)]
pub struct LiveHub {
    state: RwLock<LiveState>,
    tx: watch::Sender<u64>,
}

fn poisoned<T>(_: T) -> AppError {
    AppError::Internal("estado en vivo inaccesible".to_owned())
}

impl LiveHub {
    /// Envuelve un estado inicial.
    pub fn new(state: LiveState) -> Self {
        let (tx, _rx) = watch::channel(state.version());
        Self {
            state: RwLock::new(state),
            tx,
        }
    }

    /// Receptor de versiones para esperar cambios.
    pub fn subscribe(&self) -> watch::Receiver<u64> {
        self.tx.subscribe()
    }

    /// Lee el estado.
    pub fn read<R>(&self, f: impl FnOnce(&LiveState) -> R) -> Result<R, AppError> {
        let guard = self.state.read().map_err(poisoned)?;
        Ok(f(&guard))
    }

    /// Modifica el estado y avisa a quienes esperan si la versión cambió.
    pub fn write<R>(&self, f: impl FnOnce(&mut LiveState) -> R) -> Result<R, AppError> {
        let (out, version) = {
            let mut guard = self.state.write().map_err(poisoned)?;
            let out = f(&mut guard);
            (out, guard.version())
        };
        self.tx.send_if_modified(|v| {
            let changed = *v != version;
            *v = version;
            changed
        });
        Ok(out)
    }
}

/// Valida un id de dispositivo: 1–32 caracteres `[A-Za-z0-9_-]`.
pub fn validate_device_id(id: &str) -> Result<(), AppError> {
    let ok = !id.is_empty()
        && id.len() <= 32
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_');
    if ok {
        Ok(())
    } else {
        Err(AppError::BadRequest {
            message: format!("id de dispositivo inválido: '{id}'"),
            details: serde_json::json!({ "param": "device_id", "pattern": "^[A-Za-z0-9_-]{1,32}$" }),
        })
    }
}

/// Lee un cuerpo JSON con el formato de error del contrato.
pub fn parse_body<T: for<'de> Deserialize<'de>>(bytes: &[u8]) -> Result<T, AppError> {
    let raw: &[u8] = if bytes.iter().all(u8::is_ascii_whitespace) {
        b"{}"
    } else {
        bytes
    };
    serde_json::from_slice(raw).map_err(|e| AppError::BadRequest {
        message: format!("cuerpo JSON inválido: {e}"),
        details: Value::Null,
    })
}

#[cfg(test)]
#[allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::indexing_slicing,
    clippy::panic
)]
mod tests {
    use super::*;

    fn asset(
        id: &str,
        mat: &str,
        stock: Option<f64>,
        s: Option<f64>,
        big_s: Option<f64>,
    ) -> LiveAsset {
        asset_from_seed(
            AssetSeed {
                equipment_id: id.into(),
                equipment_type: Some("Bomba".into()),
                class: "A".into(),
                material_id: mat.into(),
                material_description: "Rodamiento".into(),
                unit: "UND".into(),
                supplier_id: Some("PV-01".into()),
                lead_time: Some(LeadTimeSeed {
                    p50_days: Some(40.0),
                }),
                stock_last: stock,
                recommendation: Some(RecommendationSeed {
                    p2: Some(PolicySeed {
                        action: Some("none".into()),
                        s,
                        big_s,
                        position: stock,
                        suggested_qty: None,
                    }),
                }),
            },
            Some(MaterialSuppliersSeed {
                alternatives: vec![
                    SupplierOptionSeed {
                        supplier_id: "PV-02".into(),
                        lead_time_p50_days: Some(25.0),
                    },
                    SupplierOptionSeed {
                        supplier_id: "PV-03".into(),
                        lead_time_p50_days: Some(60.0),
                    },
                ],
            }),
        )
    }

    fn state() -> LiveState {
        let mut assets = BTreeMap::new();
        for a in [
            asset("ACT-001", "MAT-001", Some(2.0), Some(1.0), Some(3.0)),
            asset("ACT-002", "MAT-002", Some(0.0), Some(0.0), Some(1.0)),
            asset("ACT-003", "MAT-003", Some(5.0), None, None),
            asset("ACT-004", "MAT-004", Some(1.0), Some(0.0), Some(2.0)),
        ] {
            assets.insert(a.equipment_id.clone(), a);
        }
        let edges = vec![
            Edge {
                from: "ACT-001".into(),
                to: "ACT-002".into(),
                kind: EdgeKind::Hard,
                factor: 1.0,
                reason: "r".into(),
            },
            Edge {
                from: "ACT-002".into(),
                to: "ACT-003".into(),
                kind: EdgeKind::Soft,
                factor: 0.4,
                reason: "r".into(),
            },
            Edge {
                from: "ACT-003".into(),
                to: "ACT-004".into(),
                kind: EdgeKind::Hard,
                factor: 1.0,
                reason: "r".into(),
            },
        ];
        LiveState::new(assets, edges, "nota".into())
    }

    fn stop() -> DamageRequest {
        DamageRequest {
            stop: Some(true),
            ..Default::default()
        }
    }

    #[test]
    fn stop_consumes_one_unit_and_recalculates_action() {
        let mut st = state();
        st.damage("ACT-001", &stop(), 10).unwrap();
        let a = st.asset("ACT-001").unwrap();
        assert_eq!(a.status, AssetStatus::Stopped);
        assert_eq!(a.cause, Some(Cause::Damage));
        assert_eq!(a.spare.stock, Some(1.0));
        assert_eq!(a.spare.position, Some(1.0));
        assert_eq!(a.spare.action.as_deref(), Some("order"));
        assert_eq!(a.spare.suggested_qty, Some(2.0));
        assert_eq!(a.spare.eta_days, Some(0.0));
        // parar otra vez no consume de nuevo
        st.damage("ACT-001", &stop(), 11).unwrap();
        assert_eq!(st.asset("ACT-001").unwrap().spare.consumed, 1.0);
    }

    #[test]
    fn stop_without_stock_reports_lead_time_and_fallback() {
        let mut st = state();
        st.damage("ACT-002", &stop(), 10).unwrap();
        let sp = &st.asset("ACT-002").unwrap().spare;
        assert_eq!(sp.stock, Some(0.0));
        assert_eq!(sp.shortage, 1.0);
        assert_eq!(sp.eta_days, Some(40.0));
        let fb = sp.fallback.as_ref().unwrap();
        assert_eq!(fb.supplier_id, "PV-02");
        assert_eq!(fb.label, "HIPOTÉTICO");
    }

    #[test]
    fn hard_edges_stop_downstream_and_soft_edges_lower_health() {
        let mut st = state();
        st.damage("ACT-001", &stop(), 10).unwrap();
        let b = st.asset("ACT-002").unwrap();
        assert_eq!(b.status, AssetStatus::Stopped);
        assert_eq!(b.cause, Some(Cause::Cascade));
        assert_eq!(b.cascade_from.as_deref(), Some("ACT-001"));
        // la cascada no consume repuesto
        assert_eq!(b.spare.consumed, 0.0);
        let c = st.asset("ACT-003").unwrap();
        assert!((c.health - 60.0).abs() < 1e-9);
        assert_eq!(c.status, AssetStatus::Degraded);
        // soft no propaga parada
        assert_eq!(st.asset("ACT-004").unwrap().status, AssetStatus::Running);
        st.repair("ACT-001", 20).unwrap();
        assert_eq!(st.asset("ACT-002").unwrap().status, AssetStatus::Running);
        assert!((st.asset("ACT-003").unwrap().health - 100.0).abs() < 1e-9);
    }

    #[test]
    fn heartbeat_watchdog_marks_offline_and_recovers() {
        let mut st = state();
        let hb = HeartbeatRequest {
            asset_id: "ACT-004".into(),
            rssi: Some(-60.0),
            uptime_s: None,
            health: None,
            fault: None,
        };
        st.heartbeat("esp32-1", &hb, 1_000).unwrap();
        assert!(!st.tick(5_000));
        assert!(st.tick(7_100));
        let a = st.asset("ACT-004").unwrap();
        assert_eq!(a.status, AssetStatus::Stopped);
        assert_eq!(a.cause, Some(Cause::CommunicationLoss));
        st.heartbeat("esp32-1", &hb, 8_000).unwrap();
        assert_eq!(st.asset("ACT-004").unwrap().status, AssetStatus::Stopped);
        st.heartbeat("esp32-1", &hb, 10_000).unwrap();
        assert!(st.tick(12_100));
        assert_eq!(st.asset("ACT-004").unwrap().status, AssetStatus::Running);
    }

    #[test]
    fn device_fault_button_stops_asset_and_reset_restores() {
        let mut st = state();
        let hb = HeartbeatRequest {
            asset_id: "ACT-001".into(),
            rssi: None,
            uptime_s: None,
            health: None,
            fault: Some(true),
        };
        st.heartbeat("esp32-1", &hb, 1_000).unwrap();
        assert_eq!(st.asset("ACT-001").unwrap().status, AssetStatus::Stopped);
        st.reset(2_000);
        let a = st.asset("ACT-001").unwrap();
        assert_eq!(a.status, AssetStatus::Running);
        assert_eq!(a.spare.consumed, 0.0);
        // El reinicio olvida el dispositivo; su próximo latido lo vuelve a registrar
        assert_eq!(a.device_id, None);
        assert!(st.snapshot(2_000).devices.is_empty());
        let ok = HeartbeatRequest { fault: None, ..hb };
        st.heartbeat("esp32-1", &ok, 3_000).unwrap();
        assert_eq!(
            st.asset("ACT-001").unwrap().device_id.as_deref(),
            Some("esp32-1")
        );
    }

    #[test]
    fn validation_errors() {
        let mut st = state();
        let bad = DamageRequest {
            health: Some(120.0),
            ..Default::default()
        };
        assert_eq!(
            st.damage("ACT-001", &bad, 1),
            Err(LiveError::OutOfRange("health"))
        );
        assert_eq!(
            st.damage("ACT-999", &stop(), 1),
            Err(LiveError::UnknownAsset("ACT-999".into()))
        );
        assert!(validate_device_id("esp32_a-1").is_ok());
        assert!(validate_device_id("bad id").is_err());
        assert!(parse_body::<DamageRequest>(b"").is_ok());
        assert!(parse_body::<DamageRequest>(b"{\"x\":1}").is_err());
    }

    #[test]
    fn cascade_view_walks_downstream() {
        let st = state();
        let v = st.cascade("ACT-001").unwrap();
        let ids: Vec<&str> = v
            .downstream
            .iter()
            .map(|n| n.equipment_id.as_str())
            .collect();
        assert_eq!(ids, ["ACT-002", "ACT-003", "ACT-004"]);
        assert_eq!(v.downstream[2].depth, 3);
        assert_eq!(st.cascade("ACT-002").unwrap().upstream.len(), 1);
    }
}
