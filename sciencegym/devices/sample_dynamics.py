"""Heuristic sample state and synthetic instrument responses for simulation.

The environment advances the following sample properties on the shared
simulation clock (`backend.get_sim_time_s()`). The response coefficients
and noise parameters have not been calibrated against laboratory data.

  1. Liquid evaporation & evaporative solute concentration (`volume_ul`, `evaporation_loss_ul`, `concentration_factor`)
  2. First-order thermal relaxation & thermal lag (`temp_c` approaching ambient or active thermal device setpoint)
  3. Suspension settling & remixing (`homogeneity` decaying at rest, recovering under stirring/pipetting, pelleting in centrifuge)
  4. Sample integrity / thermal degradation & contaminant propagation (`integrity`, `contaminants`)
  5. Well/vessel provenance lineage DAG (`lineage` tracking every `aspirate -> dispense` transfer & dilution)

`synthesize_instrument_reading` uses the simulated specimen state, seeded
noise and heuristic degradation terms. Its outputs are synthetic observations.
"""
from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from typing import Any

AMBIENT_TEMP_C: float = 22.0


def _stable_seed(*parts: Any) -> int:
    h = hashlib.sha256('|'.join(str(p) for p in parts).encode('utf-8')).hexdigest()
    return int(h[:16], 16)


def _extract_temp_setpoint(params: dict[str, Any], default_c: float) -> float:
    for k in ('temperature_c', 'temp_c', 'target_temp_c', 'setpoint_c', 'anneal_temp_c', 'oven_temp_c'):
        if k in params:
            try:
                return float(params[k])
            except (TypeError, ValueError):
                pass
    return default_c


def _extract_rpm(params: dict[str, Any], default_rpm: float = 0.0) -> float:
    for k in ('rpm', 'speed_rpm', 'stir_rpm', 'spin_rpm', 'rcf'):
        if k in params:
            try:
                return float(params[k])
            except (TypeError, ValueError):
                pass
    return default_rpm


@dataclass
class LineageEvent:
    """One recorded liquid/sample provenance transfer edge."""
    time_s: float
    kind: str  # 'init' | 'transfer' | 'mix' | 'thermal_exposure' | 'centrifuge' | 'contaminate'
    source_id: str | None
    target_id: str
    reagent: str | None = None
    volume_ul: float = 0.0
    note: str = ''

    def to_dict(self) -> dict[str, Any]:
        return {
            'time_s': round(float(self.time_s), 3),
            'kind': self.kind,
            'source_id': self.source_id,
            'target_id': self.target_id,
            'reagent': self.reagent,
            'volume_ul': round(float(self.volume_ul), 3),
            'note': self.note,
        }


@dataclass
class SpecimenPhysicsState:
    """Continuous physical & biochemical state of a specimen, vial, tube, or microplate."""
    specimen_id: str
    kind: str = 'coupon'  # 'coupon' | 'vial' | 'plate' | 'tube' | 'reference'
    is_reference: bool = False
    is_liquid_container: bool = False
    sealed: bool = False
    # Liquid & evaporation state
    initial_volume_ul: float = 0.0
    volume_ul: float = 0.0
    evaporation_loss_ul: float = 0.0
    components_ul: dict[str, float] = field(default_factory=dict)
    evaporation_base_rate_ul_s: float = 0.0035  # Assumed ~0.21 uL/min open at 22 C
    # Thermal relaxation state
    temp_c: float = AMBIENT_TEMP_C
    thermal_tau_s: float = 18.0
    max_safe_temp_c: float = 85.0
    # Suspension homogeneity & centrifugation state
    homogeneity: float = 1.0
    settling_tau_s: float = 900.0  # gradual settling over ~15 min if undisturbed
    pellet_fraction: float = 0.0
    # Molecular/material integrity & contamination
    integrity: float = 1.0
    degradation_base_rate_s: float = 1.5e-5
    contaminants: set[str] = field(default_factory=set)
    # Provenance & exposure tracking
    parent_ids: list[str] = field(default_factory=list)
    mounted_device_id: str | None = None
    total_heated_s: float = 0.0
    last_updated_s: float = 0.0
    # Bound paper-specific physical mass & spectral/chemical signature (never hardcoded defaults when provided!)
    solid_mass_mg: float = 250.0
    scientific_properties: dict[str, Any] = field(default_factory=dict)

    def total_mass_mg(self) -> float:
        """Total apparent physical mass (mg) on analytical balance: vessel/solid mass + liquid mass (1 mg/uL)."""
        if self.is_liquid_container:
            return float(self.solid_mass_mg) + float(self.volume_ul)
        return float(self.solid_mass_mg)

    @property
    def concentration_factor(self) -> float:
        """Solute concentration ratio relative to initial/transferred liquid volume (>= 1.0 under evaporation)."""
        if not self.is_liquid_container or self.volume_ul <= 1e-6:
            return 1.0
        nominal = self.volume_ul + self.evaporation_loss_ul
        if nominal <= 1e-6:
            return 1.0
        return min(3.0, nominal / max(self.volume_ul, 1e-3))

    def public_summary(self) -> dict[str, Any]:
        """Strictly actor-visible physical summary (never exposes hidden drift/degradation rates)."""
        out: dict[str, Any] = {
            'specimen_id': self.specimen_id,
            'sealed': self.sealed,
            'apparent_temp_c': round(self.temp_c, 1),
        }
        if self.is_liquid_container:
            out['apparent_volume_ul'] = round(self.volume_ul, 2)
            out['components'] = sorted(self.components_ul.keys())
        return out

    def evaluator_state(self) -> dict[str, Any]:
        """Full ground-truth physical/biochemical state (evaluator-only, never exposed directly to actor)."""
        return {
            'specimen_id': self.specimen_id,
            'kind': self.kind,
            'is_liquid_container': self.is_liquid_container,
            'sealed': self.sealed,
            'volume_ul': round(self.volume_ul, 4),
            'evaporation_loss_ul': round(self.evaporation_loss_ul, 4),
            'concentration_factor': round(self.concentration_factor, 5),
            'components_ul': {k: round(v, 4) for k, v in self.components_ul.items()},
            'temp_c': round(self.temp_c, 3),
            'homogeneity': round(self.homogeneity, 4),
            'pellet_fraction': round(self.pellet_fraction, 4),
            'integrity': round(self.integrity, 5),
            'contaminants': sorted(self.contaminants),
            'parent_ids': list(self.parent_ids),
            'total_heated_s': round(self.total_heated_s, 3),
        }


class SampleDynamicsEngine:
    """Shared-clock continuous sample evolution & provenance lineage engine."""

    def __init__(self, *, seed: int = 42):
        self.seed = int(seed)
        self.sim_time_s: float = 0.0
        self.specimens: dict[str, SpecimenPhysicsState] = {}
        self.lineage: list[LineageEvent] = []
        self._pipette_origin_id: str | None = None
        self._pipette_temp_c: float = AMBIENT_TEMP_C
        self._pipette_integrity: float = 1.0
        self._pipette_contaminants: set[str] = set()

    def reset(
        self,
        specimens: list[Any],
        initial_liquids_ul: dict[str, dict[str, float]] | None = None,
    ) -> None:
        self.sim_time_s = 0.0
        self.specimens = {}
        self.lineage = []
        self._pipette_origin_id = None
        self._pipette_temp_c = AMBIENT_TEMP_C
        self._pipette_integrity = 1.0
        self._pipette_contaminants = set()

        liq_map = initial_liquids_ul or {}
        for sp in specimens:
            sid = sp.specimen_id
            raw_kind = str(getattr(sp, 'kind', 'coupon')).lower()
            is_ref = bool(getattr(sp, 'is_reference', False))
            comps = {str(k): float(v) for k, v in liq_map.get(sid, {}).items()}
            is_liq = bool(comps) or any(tok in sid.lower() or tok in raw_kind for tok in ('vial', 'microplate', 'tube', 'well', 'flask', 'beaker', 'reservoir', 'solution', 'electrolyte'))
            tot_vol = sum(comps.values())
            if is_liq and tot_vol <= 0.0 and any(tok in sid.lower() for tok in ('vial', 'tube', 'electrolyte', 'solution')):
                # Liquid specimen without explicit pipetting table still tracks nominal 500 uL aliquot
                tot_vol = 500.0
                comps = {'sample_solution': 500.0}
            s_props = dict(getattr(sp, 'scientific_properties', None) or {})
            if 'solid_mass_mg' in s_props:
                solid_mg = float(s_props['solid_mass_mg'])
            elif is_liq:
                # Assumed empty vessel tare mass unless explicit solid_mass_mg is provided
                solid_mg = 0.0
            else:
                # Convert SpecimenSpec.mass_kg to mg when in range, else use 250 mg
                mk = float(getattr(sp, 'mass_kg', 0.0))
                solid_mg = round(mk * 1e6, 3) if 0.0 < mk <= 0.005 else 250.0
            st = SpecimenPhysicsState(
                specimen_id=sid,
                kind=raw_kind,
                is_reference=is_ref,
                is_liquid_container=is_liq,
                sealed=bool(is_ref or 'sealed' in sid.lower()),
                initial_volume_ul=tot_vol,
                volume_ul=tot_vol,
                components_ul=dict(comps),
                max_safe_temp_c=(
                    65.0
                    if any(t in sid.lower() for t in ('enzyme', 'protein', 'dna', 'rna', 'cell', 'ligand', 'bio'))
                    else (600.0 if (not is_liq and raw_kind in ('coupon_plate', 'wafer_disc', 'gold_reference', 'specimen_slide')) else 110.0)
                ),
                solid_mass_mg=solid_mg,
                scientific_properties=s_props,
            )
            self.specimens[sid] = st
            if comps:
                for rk, rv in comps.items():
                    self.lineage.append(LineageEvent(0.0, 'init', None, sid, rk, rv, 'initial_stock'))

        # Register any vessel appearing only in initial_liquids_ul
        for sid, comps in liq_map.items():
            if sid not in self.specimens:
                cdict = {str(k): float(v) for k, v in comps.items()}
                tot = sum(cdict.values())
                self.specimens[sid] = SpecimenPhysicsState(
                    specimen_id=sid,
                    kind='vial',
                    is_liquid_container=True,
                    initial_volume_ul=tot,
                    volume_ul=tot,
                    components_ul=cdict,
                )

    def _device_environment(self, dev_twin: Any) -> dict[str, Any]:
        """Infer active thermal/mechanical/agitation boundary conditions from a mounted device."""
        dtype = dev_twin.spec.device_type
        params = dev_twin.state.parameters
        lid_closed = (not dev_twin.spec.has_lid) or (not dev_twin.state.lid_open)
        env = {'temp_c': AMBIENT_TEMP_C, 'tau_s': 22.0, 'agitate': False, 'centrifuge_g': 0.0, 'sealed_chamber': lid_closed}

        if dtype in {'hotplate_stirrer', 'incubator', 'vacuum_oven', 'tube_furnace', 'pcr_thermocycler'}:
            default_t = {'incubator': 37.0, 'hotplate_stirrer': 60.0, 'vacuum_oven': 80.0, 'tube_furnace': 120.0, 'pcr_thermocycler': 72.0}[dtype]
            env['temp_c'] = _extract_temp_setpoint(params, default_t)
            env['tau_s'] = 12.0 if dtype in {'pcr_thermocycler', 'hotplate_stirrer'} else 25.0
            if dtype == 'hotplate_stirrer' or _extract_rpm(params, 0.0) > 50.0:
                env['agitate'] = True
        elif dtype == 'centrifuge' and lid_closed:
            env['temp_c'] = _extract_temp_setpoint(params, 4.0)
            env['tau_s'] = 18.0
            env['centrifuge_g'] = max(1000.0, _extract_rpm(params, 8000.0))
        elif dtype == 'spin_coater' and lid_closed:
            env['agitate'] = False
        elif dtype == 'cryostat_stage':
            env['temp_c'] = _extract_temp_setpoint(params, -20.0)
            env['tau_s'] = 15.0
        return env

    def advance(self, new_sim_time_s: float, devices: dict[str, Any]) -> None:
        """Advance all specimens analytically across [self.sim_time_s, new_sim_time_s]."""
        dt = max(0.0, float(new_sim_time_s) - self.sim_time_s)
        self.sim_time_s = max(self.sim_time_s, float(new_sim_time_s))
        if dt <= 1e-9:
            return

        # Map mounted specimens -> hosting device twin
        mounted_map: dict[str, Any] = {}
        for did, twin in devices.items():
            msid = twin.state.mounted_specimen_id
            if msid is not None:
                mounted_map[msid] = twin

        for sid, st in self.specimens.items():
            host = mounted_map.get(sid)
            st.mounted_device_id = host.device_id if host is not None else None
            env = self._device_environment(host) if host is not None else {
                'temp_c': AMBIENT_TEMP_C, 'tau_s': 24.0, 'agitate': False, 'centrifuge_g': 0.0, 'sealed_chamber': False,
            }

            # 1. First-order thermal relaxation: T(t+dt) = T_env + (T - T_env) * exp(-dt / tau)
            tau_th = max(2.0, float(env['tau_s']))
            alpha_t = 1.0 - math.exp(-dt / tau_th)
            st.temp_c += (float(env['temp_c']) - st.temp_c) * alpha_t
            if st.temp_c > 30.0:
                st.total_heated_s += dt

            # 2. Liquid evaporation (Arrhenius-like temperature acceleration, suppressed when sealed)
            if st.is_liquid_container and st.volume_ul > 1e-4 and not st.sealed:
                temp_factor = math.exp(0.045 * max(-15.0, min(80.0, st.temp_c - AMBIENT_TEMP_C)))
                chamber_damp = 0.35 if env['sealed_chamber'] else 1.0
                evap = min(st.volume_ul * 0.25, st.evaporation_base_rate_ul_s * temp_factor * chamber_damp * dt)
                if evap > 0.0:
                    st.volume_ul = max(1e-3, st.volume_ul - evap)
                    st.evaporation_loss_ul += evap

            # 3. Suspension settling vs agitation vs centrifugation
            if st.is_liquid_container and not st.is_reference:
                if env['centrifuge_g'] > 0.0:
                    # Centrifugation pellets particulates cleanly while clarifying supernatant
                    pellet_gain = 1.0 - math.exp(-dt / 4.0)
                    st.pellet_fraction = min(1.0, st.pellet_fraction + (1.0 - st.pellet_fraction) * pellet_gain)
                    st.homogeneity = max(0.35, st.homogeneity * math.exp(-dt / 12.0))
                elif env['agitate']:
                    st.homogeneity = min(1.0, st.homogeneity + (1.0 - st.homogeneity) * (1.0 - math.exp(-dt / 3.0)))
                    st.pellet_fraction = max(0.0, st.pellet_fraction * math.exp(-dt / 3.0))
                else:
                    # Gentle gravitational settling while resting undisturbed
                    st.homogeneity = max(0.55, 0.55 + (st.homogeneity - 0.55) * math.exp(-dt / st.settling_tau_s))

            # 4. Thermal / time-dependent molecular integrity decay
            if not st.is_reference:
                overheat = max(0.0, st.temp_c - st.max_safe_temp_c)
                deg_rate = st.degradation_base_rate_s * (1.0 + 0.08 * overheat * overheat)
                st.integrity = max(0.10, st.integrity * math.exp(-deg_rate * dt))

            st.last_updated_s = self.sim_time_s

    def record_aspirate(self, source_id: str, reagent: str, volume_ul: float, *, time_s: float) -> None:
        st = self.specimens.get(source_id)
        if st is None:
            return
        if st.kind not in ('coupon_plate', 'wafer_disc', 'gold_reference', 'specimen_slide'):
            st.is_liquid_container = True
        avail = st.components_ul.get(reagent, 0.0)
        st.components_ul[reagent] = max(0.0, avail - float(volume_ul))
        st.volume_ul = max(0.0, st.volume_ul - float(volume_ul))
        self._pipette_origin_id = source_id
        self._pipette_temp_c = st.temp_c
        self._pipette_integrity = st.integrity
        self._pipette_contaminants = set(st.contaminants)

    def record_dispense(self, target_id: str, reagent: str, volume_ul: float, *, time_s: float) -> None:
        st = self.specimens.get(target_id)
        if st is None:
            st = SpecimenPhysicsState(specimen_id=target_id, kind='vial', is_liquid_container=True)
            self.specimens[target_id] = st
        if st.kind not in ('coupon_plate', 'wafer_disc', 'gold_reference', 'specimen_slide'):
            st.is_liquid_container = True
        v_old = max(0.0, st.volume_ul)
        v_add = max(0.0, float(volume_ul))
        v_tot = max(1e-6, v_old + v_add)
        # Conservation-weighted temperature & integrity mixing
        st.temp_c = (st.temp_c * v_old + self._pipette_temp_c * v_add) / v_tot
        st.integrity = (st.integrity * v_old + self._pipette_integrity * v_add) / v_tot
        # Pipette jet dispensing actively re-homogenizes the destination well/vial!
        st.homogeneity = min(1.0, st.homogeneity + 0.25 * (1.0 - st.homogeneity) + 0.15)
        st.pellet_fraction = max(0.0, st.pellet_fraction * 0.5)
        st.components_ul[reagent] = st.components_ul.get(reagent, 0.0) + v_add
        st.volume_ul = v_old + v_add
        st.contaminants.update(self._pipette_contaminants)
        if self._pipette_origin_id and self._pipette_origin_id not in st.parent_ids:
            st.parent_ids.append(self._pipette_origin_id)
        self.lineage.append(LineageEvent(
            time_s=time_s,
            kind='transfer',
            source_id=self._pipette_origin_id,
            target_id=target_id,
            reagent=reagent,
            volume_ul=v_add,
            note=f'conc_x={st.concentration_factor:.3f}',
        ))

    def record_contamination(self, specimen_id: str, contaminant: str, *, time_s: float) -> None:
        st = self.specimens.get(specimen_id)
        if st is not None:
            st.contaminants.add(contaminant)
            self.lineage.append(LineageEvent(time_s, 'contaminate', None, specimen_id, contaminant, 0.0, 'cross_contamination'))

    def trace_lineage(self, specimen_id: str) -> list[dict[str, Any]]:
        """Return full upstream provenance chain for a target specimen."""
        visited: set[str] = set()
        queue = [specimen_id]
        while queue:
            cur = queue.pop(0)
            if cur in visited:
                continue
            visited.add(cur)
            st = self.specimens.get(cur)
            if st is not None:
                for p in st.parent_ids:
                    if p not in visited:
                        queue.append(p)
        return [e.to_dict() for e in self.lineage if e.target_id in visited]

    def public_snapshot(self) -> dict[str, Any]:
        return {sid: st.public_summary() for sid, st in self.specimens.items()}

    def evaluator_snapshot(self) -> dict[str, Any]:
        return {
            'sim_time_s': round(self.sim_time_s, 3),
            'specimens': {sid: st.evaluator_state() for sid, st in self.specimens.items()},
            'lineage_events': len(self.lineage),
        }


def synthesize_instrument_reading(
    *,
    device_id: str,
    device_type: str,
    category: str,
    specimen_id: str | None,
    specimen_state: SpecimenPhysicsState | None,
    parameters: dict[str, Any],
    calibrated: bool,
    calibration_expired: bool,
    background_valid: bool,
    sim_time_s: float,
    seed: int = 42,
    tare_offset_mg: float = 0.0,
) -> dict[str, Any]:
    """Generate a seeded synthetic readout with heuristic noise and degradation.

    Degradation factors (progressive, visible in physical readout rather than opaque booleans):
      - Calibration expiry -> baseline drift + lowered SNR
      - Incomplete thermal equilibration -> temperature residual error + rate/shift offset
      - Particle settling (homogeneity < 0.90) -> optical scattering attenuation
      - Evaporative concentration -> scaled absorbance / NMR peak area / mass loss
      - Sample contamination -> spurious impurity peak / elevated background
    """
    rng = random.Random(_stable_seed(seed, device_id, specimen_id, round(sim_time_s, 2), sorted(parameters.items())))
    conc = specimen_state.concentration_factor if specimen_state is not None else 1.0
    homog = specimen_state.homogeneity if specimen_state is not None else 1.0
    integ = specimen_state.integrity if specimen_state is not None else 1.0
    temp_c = specimen_state.temp_c if specimen_state is not None else AMBIENT_TEMP_C
    vol_ul = specimen_state.volume_ul if specimen_state is not None else 0.0
    contam = bool(specimen_state and specimen_state.contaminants)
    is_ref = bool(specimen_state and specimen_state.is_reference)

    # Compute quality flags & progressive degradation factors
    flags: list[str] = []
    drift = 0.0
    noise_scale = 1.0
    if calibration_expired or not calibrated:
        flags.append('calibration_drift')
        drift += 0.085
        noise_scale *= 2.4
    if not background_valid:
        flags.append('unsubtracted_background')
        drift += 0.11
        noise_scale *= 1.8
    if homog < 0.88 and specimen_state is not None and specimen_state.is_liquid_container:
        flags.append('partial_settling')
        noise_scale *= 1.4
    if integ < 0.85:
        flags.append('sample_degradation')
    if contam:
        flags.append('impurity_detected')
        noise_scale *= 1.9

    target_t = _extract_temp_setpoint(parameters, AMBIENT_TEMP_C)
    thermal_err_c = abs(temp_c - target_t) if any(k in parameters for k in ('temperature_c', 'temp_c', 'target_temp_c')) else 0.0
    if thermal_err_c > 3.0:
        flags.append('thermal_lag')

    signal_quality = 'nominal' if not flags else ('degraded:' + ','.join(flags))
    snr_db = max(6.0, round(38.0 - 9.0 * (noise_scale - 1.0) - (8.0 if contam else 0.0) + rng.gauss(0.0, 0.8), 2))

    reading: dict[str, Any] = {
        'device_id': device_id,
        'device_type': device_type,
        'specimen_id': specimen_id,
        'time_s': round(float(sim_time_s), 3),
        'status': 'complete',
        'signal_quality': signal_quality,
        'snr_db': snr_db,
        'sample_temp_c': round(temp_c + rng.gauss(0.0, 0.08 * noise_scale), 2),
    }

    # Instrument-class physical forward models (paper-bound specimen signature FIRST, explicit fallback tag!)
    sprops: dict[str, Any] = dict(specimen_state.scientific_properties) if specimen_state is not None else {}
    has_bound_sig = False

    if device_type == 'ftir_spectrometer':
        if 'band_emissivity_8_13um' in sprops:
            base_emiss = float(sprops['band_emissivity_8_13um']) * integ * homog
            has_bound_sig = True
        else:
            base_emiss = 0.04 if is_ref else (0.92 * integ * homog)
        if 'peak_wavenumber_cm1' in sprops or 'ftir_peak_cm1' in sprops:
            nom_wn = float(sprops.get('peak_wavenumber_cm1', sprops.get('ftir_peak_cm1')))
            has_bound_sig = True
        else:
            nom_wn = 1085.0
        # Uncalibrated or contaminated samples exhibit real peak shift & baseline offset
        wn_shift = (18.0 if (not calibrated or calibration_expired) else 0.0) + (22.0 if contam else 0.0)
        val = max(0.01, min(0.995, base_emiss + drift * 0.4 + rng.gauss(0.0, 0.004 * noise_scale)))
        reading.update({
            'band_emissivity_8_13um': round(val, 4),
            'peak_wavenumber_cm1': round(nom_wn + wn_shift + rng.gauss(0.0, 1.2 * noise_scale), 1),
            'baseline_offset': round(drift + rng.gauss(0.0, 0.003), 4),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type in {'uv_vis_spectrometer', 'plate_reader'}:
        # Beer-Lambert absorbance scales with concentration_factor, homogeneity, and molecular integrity
        if 'absorbance_au' in sprops:
            base_abs = float(sprops['absorbance_au']) * conc * homog * integ
            has_bound_sig = True
        else:
            base_abs = 0.012 if is_ref else (0.68 * conc * homog * integ)
        if contam:
            base_abs += 0.24
        abs_au = max(0.0, base_abs + drift + rng.gauss(0.0, 0.006 * noise_scale))
        base_rfu = float(sprops['fluorescence_rfu']) if 'fluorescence_rfu' in sprops else (120.0 if is_ref else 8450.0)
        if 'fluorescence_rfu' in sprops:
            has_bound_sig = True
        reading.update({
            'absorbance_au': round(abs_au, 4),
            'fluorescence_rfu': round(max(0.0, (base_rfu * conc * homog * integ) + rng.gauss(0.0, 65.0 * noise_scale)), 1),
            'wavelength_nm': float(parameters.get('wavelength_nm', sprops.get('wavelength_nm', 485.0))),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'xrd_diffractometer':
        if 'primary_peak_2theta_deg' in sprops or 'xrd_2theta_deg' in sprops:
            nom_2t = float(sprops.get('primary_peak_2theta_deg', sprops.get('xrd_2theta_deg')))
            has_bound_sig = True
        else:
            nom_2t = 36.85
        two_theta = nom_2t + (0.14 if not calibrated else 0.0) + rng.gauss(0.0, 0.015 * noise_scale)
        counts = max(100.0, (9800.0 * integ) + rng.gauss(0.0, 120.0 * noise_scale))
        reading.update({
            'primary_peak_2theta_deg': round(two_theta, 3),
            'peak_intensity_counts': round(counts, 1),
            'fwhm_deg': round(0.18 + (0.09 if not calibrated else 0.0) + abs(rng.gauss(0.0, 0.01)), 3),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'nmr_spectrometer':
        if 'chemical_shift_ppm' in sprops or 'nmr_shift_ppm' in sprops:
            nom_ppm = float(sprops.get('chemical_shift_ppm', sprops.get('nmr_shift_ppm')))
            has_bound_sig = True
        else:
            nom_ppm = 3.04
        fwhm_hz = 0.72 + (1.85 if (not calibrated or calibration_expired) else 0.0) + (0.65 * (1.0 - homog)) + abs(rng.gauss(0.0, 0.04))
        area = max(0.0, 100.0 * conc * integ + rng.gauss(0.0, 0.8 * noise_scale))
        reading.update({
            'chemical_shift_ppm': round(nom_ppm + (0.18 if not calibrated else 0.0) + rng.gauss(0.0, 0.004 * noise_scale), 4),
            'integrated_peak_area': round(area, 2),
            'linewidth_fwhm_hz': round(fwhm_hz, 3),
            'impurity_peaks': 1 if contam else 0,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'potentiostat_cell':
        temp_boost = 0.35 * (temp_c - AMBIENT_TEMP_C)
        nom_fe = float(sprops['faradaic_efficiency_pct']) if 'faradaic_efficiency_pct' in sprops else 91.4
        nom_op = float(sprops['overpotential_mv']) if 'overpotential_mv' in sprops else 265.0
        has_bound_sig = ('faradaic_efficiency_pct' in sprops or 'overpotential_mv' in sprops)
        fe_pct = max(5.0, min(99.5, (nom_fe * integ * homog - (18.0 if contam else 0.0) - drift * 40.0 + rng.gauss(0.0, 0.6 * noise_scale))))
        overpot_mv = max(40.0, nom_op - temp_boost + (35.0 if contam else 0.0) + drift * 120.0 + rng.gauss(0.0, 3.0 * noise_scale))
        reading.update({
            'faradaic_efficiency_pct': round(fe_pct, 2),
            'overpotential_mv': round(overpot_mv, 1),
            'current_density_ma_cm2': round(max(1.0, 50.0 * conc + rng.gauss(0.0, 0.8 * noise_scale)), 2),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'analytical_balance':
        # Apparent mass = actual vessel/solid + liquid mass - tare_offset_mg + thermal convection buoyancy drift
        buoy_mg = -0.18 * (temp_c - AMBIENT_TEMP_C)
        if specimen_state is not None:
            gross_mg = specimen_state.total_mass_mg()
            has_bound_sig = ('solid_mass_mg' in sprops) or specimen_state.is_liquid_container
        else:
            gross_mg = 0.0
        net_mg = max(0.0, gross_mg - float(tare_offset_mg) + buoy_mg + drift * 15.0 + rng.gauss(0.0, 0.05 * noise_scale))
        reading.update({
            'gross_mass_mg': round(gross_mg, 3),
            'tare_offset_mg': round(float(tare_offset_mg), 3),
            'mass_mg': round(net_mg, 3),
            'stability_flag': thermal_err_c < 2.0 and calibrated,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'uv_ozone_cleaner':
        # 185/254 nm UV-Ozone surface photo-oxidation: hydrophilic contact angle reduction & organic cleaning
        uv_min = float(parameters.get('duration_min', 15.0))
        nom_wca = float(sprops.get('post_uvo_wca_deg', 12.0))
        has_bound_sig = 'post_uvo_wca_deg' in sprops
        wca_eff = max(2.0, min(85.0, nom_wca + (10.0 if contam else 0.0) + rng.gauss(0.0, 0.8 * noise_scale)))
        reading.update({
            'uv_irradiance_mw_cm2': round(15.0 + rng.gauss(0.0, 0.3), 2),
            'treatment_min': round(uv_min, 1),
            'post_uvo_wca_deg': round(wca_eff, 2),
            'surface_clean_verified': wca_eff < 25.0,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'bet_surface_analyzer':
        # 77 K N2 physisorption BET specific surface area (m2/g) & BJH pore size (nm)
        nom_bet = float(sprops.get('bet_surface_area_m2_g', sprops.get('surface_area_m2_g', 1482.0)))
        nom_pore = float(sprops.get('pore_size_nm', 2.14))
        has_bound_sig = any(k in sprops for k in ('bet_surface_area_m2_g', 'surface_area_m2_g', 'pore_size_nm'))
        # Pore blockage by adsorbed moisture/contaminants lowers apparent BET area
        bet_eff = max(1.0, nom_bet * integ * (0.72 if contam else 1.0) + rng.gauss(0.0, max(1.0, nom_bet * 0.01) * noise_scale))
        pore_eff = max(0.3, nom_pore * (0.90 if contam else 1.0) + rng.gauss(0.0, 0.04 * noise_scale))
        reading.update({
            'bet_surface_area_m2_g': round(bet_eff, 1),
            'surface_area_m2_g': round(bet_eff, 1),
            'pore_size_nm': round(pore_eff, 3),
            'analysis_temp_k': 77.3,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'icp_ms':
        # 1550 W Ar ICP-MS trace elemental analysis: concentration (ppb) & catalyst metal loading (wt%)
        nom_ppb = float(sprops.get('element_conc_ppb', 12.4))
        nom_wt = float(sprops.get('metal_loading_wt_pct', 4.82))
        has_bound_sig = any(k in sprops for k in ('element_conc_ppb', 'metal_loading_wt_pct'))
        ppb_eff = max(0.01, nom_ppb * conc * homog * (1.45 if contam else 1.0) + (2.5 if not calibrated else 0.0) + rng.gauss(0.0, max(0.05, nom_ppb * 0.012) * noise_scale))
        wt_eff = max(0.01, min(99.5, nom_wt * integ + (0.6 if contam else 0.0) + rng.gauss(0.0, 0.04 * noise_scale)))
        reading.update({
            'element_conc_ppb': round(ppb_eff, 3),
            'metal_loading_wt_pct': round(wt_eff, 3),
            'plasma_power_w': float(parameters.get('plasma_power_w', 1550.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'dls_zetasizer':
        # Dynamic Light Scattering (DLS/MADLS) hydrodynamic diameter (nm), PDI, & M3-PALS Zeta Potential (mV)
        nom_zavg = float(sprops.get('z_average_nm', sprops.get('hydrodynamic_diameter_nm', 84.2)))
        nom_pdi = float(sprops.get('pdi', 0.082))
        nom_zeta = float(sprops.get('zeta_potential_mv', -28.4))
        has_bound_sig = any(k in sprops for k in ('z_average_nm', 'hydrodynamic_diameter_nm', 'pdi', 'zeta_potential_mv'))
        # Settling/aggregation increases apparent hydrodynamic size & PDI!
        agg_fac = 1.0 + 0.65 * (1.0 - homog) + (0.35 if contam else 0.0)
        zavg_eff = max(1.0, nom_zavg * agg_fac + rng.gauss(0.0, max(0.3, nom_zavg * 0.015) * noise_scale))
        pdi_eff = max(0.01, min(1.0, nom_pdi + 0.25 * (1.0 - homog) + (0.18 if contam else 0.0) + rng.gauss(0.0, 0.008 * noise_scale)))
        zeta_eff = nom_zeta * integ + (8.0 if contam else 0.0) + rng.gauss(0.0, 0.6 * noise_scale)
        reading.update({
            'z_average_nm': round(zavg_eff, 2),
            'hydrodynamic_diameter_nm': round(zavg_eff, 2),
            'pdi': round(pdi_eff, 3),
            'zeta_potential_mv': round(zeta_eff, 2),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'dsc_calorimeter':
        # Differential scanning calorimetry: glass transition Tg (C), melting Tm (C), & enthalpy dH (J/g)
        nom_tg = float(sprops.get('glass_transition_c', sprops.get('tg_c', 88.4)))
        nom_tm = float(sprops.get('melting_temp_c', sprops.get('tm_c', 164.2)))
        nom_dh = float(sprops.get('enthalpy_j_g', 62.5))
        has_bound_sig = any(k in sprops for k in ('glass_transition_c', 'tg_c', 'melting_temp_c', 'tm_c', 'enthalpy_j_g'))
        tg_eff = nom_tg - (6.0 if contam else 0.0) + (1.4 if not calibrated else 0.0) + rng.gauss(0.0, 0.35 * noise_scale)
        tm_eff = nom_tm * (0.98 if contam else 1.0) + (1.4 if not calibrated else 0.0) + rng.gauss(0.0, 0.4 * noise_scale)
        dh_eff = max(1.0, nom_dh * integ - (8.0 if contam else 0.0) + rng.gauss(0.0, 0.5 * noise_scale))
        reading.update({
            'glass_transition_c': round(tg_eff, 2),
            'tg_c': round(tg_eff, 2),
            'melting_temp_c': round(tm_eff, 2),
            'tm_c': round(tm_eff, 2),
            'enthalpy_j_g': round(dh_eff, 2),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'gc_ms':
        # 70 eV EI-MS GC-MS: base-peak m/z, retention time (min), & chromatographic selectivity/yield (%)
        nom_mz = float(sprops.get('gcms_mz', sprops.get('mz_peak', 148.1)))
        nom_rt = float(sprops.get('retention_time_min', 8.32))
        nom_sel = float(sprops.get('gc_selectivity_pct', sprops.get('yield_pct', 93.4)))
        has_bound_sig = any(k in sprops for k in ('gcms_mz', 'mz_peak', 'retention_time_min', 'gc_selectivity_pct', 'yield_pct'))
        sel_eff = max(1.0, min(99.8, nom_sel * integ * homog - (15.0 if contam else 0.0) - drift * 25.0 + rng.gauss(0.0, 0.4 * noise_scale)))
        reading.update({
            'gcms_mz': round(nom_mz + (0.25 if not calibrated else 0.0) + rng.gauss(0.0, 0.02 * noise_scale), 2),
            'retention_time_min': round(max(0.5, nom_rt + rng.gauss(0.0, 0.025 * noise_scale)), 3),
            'gc_selectivity_pct': round(sel_eff, 2),
            'yield_pct': round(sel_eff, 2),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'tga_analyzer':
        # Thermogravimetric analysis: decomposition onset T_d5% (C) & residual char/ash mass (%)
        nom_td = float(sprops.get('decomposition_temp_c', sprops.get('td5_temp_c', 385.0)))
        nom_res = float(sprops.get('residual_mass_pct', 64.8))
        has_bound_sig = any(k in sprops for k in ('decomposition_temp_c', 'td5_temp_c', 'residual_mass_pct'))
        td_eff = max(60.0, nom_td * integ - (28.0 if contam else 0.0) + rng.gauss(0.0, 1.8 * noise_scale))
        res_eff = max(0.0, min(100.0, nom_res + (6.0 if contam else 0.0) + rng.gauss(0.0, 0.4 * noise_scale)))
        reading.update({
            'decomposition_temp_c': round(td_eff, 1),
            'td5_temp_c': round(td_eff, 1),
            'residual_mass_pct': round(res_eff, 2),
            'purge_gas_ml_min': float(parameters.get('purge_flow_ml_min', 60.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'confocal_microscope':
        # Confocal Airyscan 2 laser-scanning fluorescence: channel intensity (a.u.), Pearson colocalization, Z-stack depth
        nom_fluo = float(sprops.get('confocal_fluorescence_au', sprops.get('fluorescence_rfu', 4250.0)))
        nom_coloc = float(sprops.get('colocalization_pearson_r', 0.86))
        has_bound_sig = any(k in sprops for k in ('confocal_fluorescence_au', 'fluorescence_rfu', 'colocalization_pearson_r'))
        fluo_eff = max(20.0, nom_fluo * conc * homog * integ * (0.70 if contam else 1.0) + rng.gauss(0.0, nom_fluo * 0.02 * noise_scale))
        coloc_eff = max(-1.0, min(0.995, nom_coloc * integ - (0.18 if contam else 0.0) - (0.08 if not calibrated else 0.0) + rng.gauss(0.0, 0.012 * noise_scale)))
        reading.update({
            'confocal_fluorescence_au': round(fluo_eff, 1),
            'colocalization_pearson_r': round(coloc_eff, 3),
            'z_stack_thickness_um': float(parameters.get('z_stack_um', 42.0)),
            'laser_line_nm': float(parameters.get('laser_nm', 488.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'lc_ms':
        # AJS-ESI Triple Quadrupole LC-MS/MS: exact m/z transition, LC retention time, & quantitative TIC peak area
        nom_mz = float(sprops.get('precursor_mz', sprops.get('mz_peak', 412.2)))
        nom_rt = float(sprops.get('retention_time_min', 6.45))
        nom_area = float(sprops.get('ms_peak_area', 1.45e6))
        has_bound_sig = any(k in sprops for k in ('precursor_mz', 'mz_peak', 'retention_time_min', 'ms_peak_area'))
        mz_shift = (0.35 if (not calibrated or calibration_expired) else 0.0)
        area_eff = max(100.0, nom_area * conc * homog * integ * (0.72 if contam else 1.0) + rng.gauss(0.0, nom_area * 0.015 * noise_scale))
        reading.update({
            'precursor_mz': round(nom_mz + mz_shift + rng.gauss(0.0, 0.02 * noise_scale), 3),
            'mz_peak': round(nom_mz + mz_shift + rng.gauss(0.0, 0.02 * noise_scale), 3),
            'retention_time_min': round(max(0.2, nom_rt + (0.45 if contam else 0.0) + rng.gauss(0.0, 0.03 * noise_scale)), 3),
            'ms_peak_area': round(area_eff, 1),
            'impurity_ions_detected': 1 if contam else 0,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'thermal_evaporator':
        # Resistive thermal evaporation with Inficon QCM thickness & deposition rate monitor
        nom_thick = float(sprops.get('deposited_thickness_nm', parameters.get('thickness_nm', 100.0)))
        nom_rate = float(parameters.get('rate_a_s', sprops.get('deposition_rate_a_s', 0.8)))
        has_bound_sig = any(k in sprops for k in ('deposited_thickness_nm', 'deposition_rate_a_s'))
        thick_eff = max(1.0, nom_thick * (1.0 - (0.12 if contam else 0.0)) + rng.gauss(0.0, 0.8 * noise_scale))
        reading.update({
            'deposited_thickness_nm': round(thick_eff, 2),
            'deposition_rate_a_s': round(max(0.05, nom_rate + rng.gauss(0.0, 0.03 * noise_scale)), 2),
            'base_pressure_torr': round(2.1e-6 * (6.0 if contam else 1.0), 9),
            'qcm_verified': not contam,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'ellipsometer':
        # Rotating-compensator spectroscopic ellipsometry: thin-film thickness (nm), optical constants (n, k), & fit MSE
        nom_thick = float(sprops.get('film_thickness_nm', sprops.get('thickness_nm', 124.8)))
        nom_n = float(sprops.get('refractive_index_n', 1.942))
        has_bound_sig = any(k in sprops for k in ('film_thickness_nm', 'thickness_nm', 'refractive_index_n'))
        d_nm = max(1.0, nom_thick * (1.0 + (0.06 if not calibrated else 0.0)) + (8.5 if contam else 0.0) + rng.gauss(0.0, 0.45 * noise_scale))
        n_eff = max(1.05, nom_n + (0.04 if not calibrated else 0.0) + rng.gauss(0.0, 0.004 * noise_scale))
        mse = max(0.4, 1.35 + (3.2 if not calibrated else 0.0) + (2.5 if contam else 0.0) + abs(rng.gauss(0.0, 0.15 * noise_scale)))
        reading.update({
            'film_thickness_nm': round(d_nm, 2),
            'thickness_nm': round(d_nm, 2),
            'refractive_index_n': round(n_eff, 4),
            'fit_mse': round(mse, 2),
            'aoi_deg': float(parameters.get('aoi_deg', 65.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'drying_oven':
        # Forced-convection atmospheric drying & low-temperature thermal curing/moisture removal
        target_t_dry = _extract_temp_setpoint(parameters, 80.0)
        nom_res_moist = float(sprops.get('residual_moisture_pct', 0.45))
        has_bound_sig = 'residual_moisture_pct' in sprops
        moist_pct = max(0.02, nom_res_moist + (0.04 * thermal_err_c) + (1.2 if contam else 0.0) + rng.gauss(0.0, 0.05 * noise_scale))
        reading.update({
            'chamber_temp_c': round(temp_c, 2),
            'setpoint_temp_c': round(target_t_dry, 2),
            'residual_moisture_pct': round(moist_pct, 3),
            'fan_speed_pct': float(parameters.get('fan_pct', 60.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'plasma_cleaner':
        # RF air/O2 plasma surface activation: reduces water contact angle & removes organic surface residue
        rf_w = float(parameters.get('rf_power_w', 18.0))
        nom_wca_post = float(sprops.get('post_plasma_wca_deg', 14.5))
        has_bound_sig = 'post_plasma_wca_deg' in sprops
        wca_post = max(3.0, min(90.0, nom_wca_post + (12.0 if contam else 0.0) + rng.gauss(0.0, 0.9 * noise_scale)))
        reading.update({
            'rf_power_w': round(rf_w, 1),
            'chamber_vacuum_mtorr': round(280.0 + rng.gauss(0.0, 12.0), 1),
            'post_plasma_wca_deg': round(wca_post, 2),
            'surface_activation_ok': wca_post < 35.0,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'contact_angle_goniometer':
        # Optical sessile-drop water contact angle (deg) & surface free energy (mN/m)
        nom_wca = float(sprops.get('water_contact_angle_deg', sprops.get('contact_angle_deg', 112.5)))
        has_bound_sig = any(k in sprops for k in ('water_contact_angle_deg', 'contact_angle_deg'))
        # Contamination / poor calibration shifts apparent WCA toward hydrophilic/drifted baseline
        wca_eff = max(2.0, min(176.0, nom_wca * (0.85 if contam else 1.0) + (4.5 if not calibrated else 0.0) + rng.gauss(0.0, 0.8 * noise_scale)))
        # Young-Dupre estimate of surface energy from WCA
        sfe_mn_m = max(5.0, min(80.0, 72.8 * ((1.0 + math.cos(math.radians(wca_eff))) ** 2) / 4.0))
        reading.update({
            'water_contact_angle_deg': round(wca_eff, 2),
            'contact_angle_deg': round(wca_eff, 2),
            'surface_energy_mn_m': round(sfe_mn_m, 2),
            'droplet_volume_ul': float(parameters.get('droplet_volume_ul', 5.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'pl_fluorometer':
        # Steady-state photoluminescence (PL) peak wavelength, PLQY, and TCSPC carrier lifetime (TRPL)
        nom_pl_nm = float(sprops.get('pl_peak_nm', sprops.get('emission_peak_nm', 765.0)))
        nom_tau_ns = float(sprops.get('pl_lifetime_ns', sprops.get('trpl_lifetime_ns', 142.0)))
        nom_plqy = float(sprops.get('plqy_pct', 34.5))
        has_bound_sig = any(k in sprops for k in ('pl_peak_nm', 'emission_peak_nm', 'pl_lifetime_ns', 'trpl_lifetime_ns', 'plqy_pct'))
        nm_shift = (6.5 if (not calibrated or calibration_expired) else 0.0) + (4.0 if contam else 0.0)
        tau_eff = max(0.2, nom_tau_ns * integ * homog * (0.65 if contam else 1.0) + rng.gauss(0.0, max(0.05, nom_tau_ns * 0.015) * noise_scale))
        plqy_eff = max(0.1, min(99.5, nom_plqy * integ * homog - (8.0 if contam else 0.0) - drift * 15.0 + rng.gauss(0.0, 0.45 * noise_scale)))
        reading.update({
            'pl_peak_nm': round(nom_pl_nm + nm_shift + rng.gauss(0.0, 0.6 * noise_scale), 2),
            'pl_lifetime_ns': round(tau_eff, 2),
            'trpl_lifetime_ns': round(tau_eff, 2),
            'plqy_pct': round(plqy_eff, 2),
            'excitation_nm': float(parameters.get('excitation_nm', sprops.get('excitation_nm', 450.0))),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'tem_microscope':
        # 200 kV HR-TEM / STEM HAADF lattice d-spacing, nanoparticle size & Super-X EDS readout
        nom_d_nm = float(sprops.get('lattice_d_spacing_nm', sprops.get('d_spacing_nm', 0.235)))
        nom_size_nm = float(sprops.get('particle_size_nm', sprops.get('domain_size_nm', 12.4)))
        has_bound_sig = any(k in sprops for k in ('lattice_d_spacing_nm', 'd_spacing_nm', 'particle_size_nm', 'domain_size_nm'))
        d_eff = max(0.05, nom_d_nm + (0.014 if not calibrated else 0.0) + rng.gauss(0.0, 0.002 * noise_scale))
        sz_eff = max(0.5, nom_size_nm * (1.0 + (0.25 if contam else 0.0)) + rng.gauss(0.0, 0.18 * noise_scale))
        reading.update({
            'lattice_d_spacing_nm': round(d_eff, 4),
            'particle_size_nm': round(sz_eff, 2),
            'accelerating_voltage_kv': float(parameters.get('voltage_kv', 200.0)),
            'column_vacuum_pa': round(1.2e-7 * (8.0 if contam else 1.0), 10),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'hydrothermal_autoclave':
        # Solvothermal / hydrothermal synthesis conversion & autogenous pressure physics
        target_t_auto = _extract_temp_setpoint(parameters, 180.0)
        # Autogenous vapor pressure estimate for aqueous/ethanol solvothermal vessel (bar)
        p_bar = round(max(1.0, min(120.0, 1.01 * math.exp(0.032 * max(0.0, temp_c - 100.0)))), 2)
        nom_conv = float(sprops.get('crystallinity_pct', sprops.get('conversion_pct', 94.5)))
        has_bound_sig = any(k in sprops for k in ('crystallinity_pct', 'conversion_pct', 'autoclave_temp_c'))
        # Thermal equilibration factor boosts crystallinity toward paper target
        eq_fac = max(0.55, min(1.0, 1.0 - thermal_err_c / max(40.0, target_t_auto)))
        conv_pct = max(5.0, min(99.8, nom_conv * eq_fac * integ - (12.0 if contam else 0.0) + rng.gauss(0.0, 0.4 * noise_scale)))
        reading.update({
            'autoclave_temp_c': round(temp_c, 2),
            'autogenous_pressure_bar': p_bar,
            'crystallinity_pct': round(conv_pct, 2),
            'conversion_pct': round(conv_pct, 2),
            'sealed_ptfe_liner': True,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'xps_spectrometer':
        # Monochromated Al K-alpha (1486.6 eV) XPS core-level binding energy & surface atomic concentration
        nom_be = float(sprops.get('binding_energy_ev', sprops.get('xps_binding_energy_ev', 284.8)))
        nom_at = float(sprops.get('atomic_percent', sprops.get('surface_atomic_pct', 24.5)))
        has_bound_sig = any(k in sprops for k in ('binding_energy_ev', 'xps_binding_energy_ev', 'atomic_percent', 'surface_atomic_pct'))
        # Charging shift if uncalibrated/un-neutralized or adventitious carbon contamination
        be_shift = (0.45 if (not calibrated or calibration_expired) else 0.0) + (0.30 if contam else 0.0)
        fwhm_ev = 0.85 + (0.35 if not calibrated else 0.0) + (0.25 if contam else 0.0) + abs(rng.gauss(0.0, 0.03 * noise_scale))
        at_pct = max(0.2, min(99.5, nom_at * integ - (4.5 if contam else 0.0) + rng.gauss(0.0, 0.35 * noise_scale)))
        reading.update({
            'binding_energy_ev': round(nom_be + be_shift + rng.gauss(0.0, 0.04 * noise_scale), 2),
            'atomic_percent': round(at_pct, 2),
            'fwhm_ev': round(fwhm_ev, 3),
            'uhv_pressure_mbar': round(2.4e-9 * (10.0 if contam else 1.0), 11),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'sourcemeter_smu':
        # 4-wire Kelvin I-V / J-V / sheet resistance & solar/optoelectronic SMU readout
        nom_r4w = float(sprops.get('sheet_resistance_ohm_sq', sprops.get('resistance_ohm', 100.0)))
        nom_voc = float(sprops.get('voc_v', 1.12))
        nom_jsc = float(sprops.get('jsc_ma_cm2', 24.5))
        nom_pce = float(sprops.get('pce_pct', 21.8))
        has_bound_sig = any(k in sprops for k in ('sheet_resistance_ohm_sq', 'resistance_ohm', 'voc_v', 'jsc_ma_cm2', 'pce_pct', 'current_ma'))
        r_eff = max(0.05, nom_r4w / max(0.25, integ) * (1.0 + (0.35 if contam else 0.0) + drift * 1.5) + rng.gauss(0.0, 0.25 * noise_scale))
        voc_eff = max(0.05, nom_voc * integ - (0.12 if contam else 0.0) - drift * 0.2 + rng.gauss(0.0, 0.004 * noise_scale))
        jsc_eff = max(0.1, nom_jsc * integ * homog - drift * 3.0 + rng.gauss(0.0, 0.08 * noise_scale))
        pce_eff = max(0.5, nom_pce * integ * homog - (3.5 if contam else 0.0) - drift * 8.0 + rng.gauss(0.0, 0.12 * noise_scale))
        v_src = float(parameters.get('voltage_v', 1.25))
        i_ma = float(sprops['current_ma']) * integ if 'current_ma' in sprops else (v_src / max(0.05, r_eff)) * 1000.0
        reading.update({
            'resistance_ohm': round(r_eff, 3),
            'sheet_resistance_ohm_sq': round(r_eff, 3),
            'current_ma': round(i_ma + rng.gauss(0.0, 0.05 * noise_scale), 3),
            'voltage_v': round(v_src, 4),
            'voc_v': round(voc_eff, 4),
            'jsc_ma_cm2': round(jsc_eff, 3),
            'pce_pct': round(pce_eff, 2),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'ipce_eqe_system':
        # Lock-in EQE / IPCE spectral quantum efficiency & integrated Jsc readout (Enlitech QE-R)
        nom_eqe = float(sprops.get('peak_eqe_pct', sprops.get('eqe_pct', 93.4)))
        nom_jsc = float(sprops.get('integrated_jsc_ma_cm2', sprops.get('jsc_ma_cm2', 25.4)))
        nom_bandgap = float(sprops.get('bandgap_ev', 1.55))
        has_bound_sig = any(k in sprops for k in ('peak_eqe_pct', 'eqe_pct', 'integrated_jsc_ma_cm2', 'jsc_ma_cm2', 'bandgap_ev'))
        cal_pen = 6.5 if (not calibrated or calibration_expired) else 0.0
        eqe_eff = max(1.0, min(99.5, nom_eqe * integ * homog - cal_pen - (8.0 if contam else 0.0) + rng.gauss(0.0, 0.35 * noise_scale)))
        jsc_eff = max(0.2, nom_jsc * (eqe_eff / max(1.0, nom_eqe)) + rng.gauss(0.0, 0.08 * noise_scale))
        reading.update({
            'peak_eqe_pct': round(eqe_eff, 2),
            'eqe_pct': round(eqe_eff, 2),
            'integrated_jsc_ma_cm2': round(jsc_eff, 3),
            'bandgap_ev': round(nom_bandgap + rng.gauss(0.0, 0.005 * noise_scale), 3),
            'chopper_freq_hz': float(parameters.get('chopper_freq_hz', 135.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'blade_coater':
        # Automated heated vacuum film blade / slot-die applicator (MTI MSK-AFA-III)
        gap_um = float(parameters.get('blade_gap_um', sprops.get('blade_gap_um', 150.0)))
        speed_mm_s = float(parameters.get('coating_speed_mm_s', sprops.get('coating_speed_mm_s', 25.0)))
        nom_thick_nm = float(sprops.get('film_thickness_nm', sprops.get('thickness_nm', 450.0)))
        has_bound_sig = any(k in sprops for k in ('film_thickness_nm', 'thickness_nm', 'blade_gap_um', 'uniformity_pct'))
        # Landau-Levich wet-to-dry film thickness response + uniformity degradation if contaminated
        t_eff = max(5.0, nom_thick_nm * (0.92 + 0.08 * homog) * (1.0 + (0.14 if contam else 0.0)) + rng.gauss(0.0, 4.5 * noise_scale))
        unif = max(50.0, min(99.8, 97.5 * homog * integ - (12.0 if contam else 0.0) + rng.gauss(0.0, 0.4 * noise_scale)))
        reading.update({
            'film_thickness_nm': round(t_eff, 1),
            'blade_gap_um': round(gap_um, 1),
            'coating_speed_mm_s': round(speed_mm_s, 1),
            'bed_temp_c': round(_extract_temp_setpoint(parameters, 65.0), 1),
            'vacuum_chuck_kpa': -85.0,
            'uniformity_pct': round(unif, 2),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'stylus_profilometer':
        # Contact diamond stylus step-height & surface roughness metrology (Bruker DektakXT)
        nom_step_nm = float(sprops.get('step_height_nm', sprops.get('film_thickness_nm', 482.5)))
        nom_ra_nm = float(sprops.get('surface_roughness_ra_nm', sprops.get('roughness_nm', 1.84)))
        has_bound_sig = any(k in sprops for k in ('step_height_nm', 'film_thickness_nm', 'surface_roughness_ra_nm', 'roughness_nm'))
        cal_off = 18.0 if (not calibrated or calibration_expired) else 0.0
        step_eff = max(1.0, nom_step_nm * integ + cal_off + (24.0 if contam else 0.0) + rng.gauss(0.0, 1.2 * noise_scale))
        ra_eff = max(0.1, nom_ra_nm * (1.0 + (1.8 if contam else 0.0)) + (0.9 if not calibrated else 0.0) + abs(rng.gauss(0.0, 0.08 * noise_scale)))
        reading.update({
            'step_height_nm': round(step_eff, 2),
            'film_thickness_nm': round(step_eff, 2),
            'surface_roughness_ra_nm': round(ra_eff, 3),
            'stylus_force_mg': float(parameters.get('stylus_force_mg', 3.0)),
            'scan_length_um': float(parameters.get('scan_length_um', 2000.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'ald_reactor':
        # Thermal Atomic Layer Deposition (Veeco Savannah S200): growth-per-cycle thickness & conformality
        cycles = float(parameters.get('cycles', sprops.get('ald_cycles', 120.0)))
        gpc_a = float(sprops.get('growth_per_cycle_a', 1.05))
        nom_thick_nm = float(sprops.get('deposited_thickness_nm', sprops.get('film_thickness_nm', cycles * gpc_a / 10.0)))
        has_bound_sig = any(k in sprops for k in ('deposited_thickness_nm', 'film_thickness_nm', 'ald_cycles', 'growth_per_cycle_a'))
        t_eff = max(0.5, nom_thick_nm * integ + (1.8 if contam else 0.0) + rng.gauss(0.0, 0.15 * noise_scale))
        reading.update({
            'deposited_thickness_nm': round(t_eff, 2),
            'film_thickness_nm': round(t_eff, 2),
            'reactor_temp_c': round(_extract_temp_setpoint(parameters, 200.0), 1),
            'base_pressure_torr': round(0.15 * (4.0 if contam else 1.0), 3),
            'ald_cycles': int(round(cycles)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'solar_simulator':
        # Class AAA AM1.5G Solar Simulator (Newport Oriel Sol3A / Enlitech SS-X50) photovoltaic J-V readout
        irrad_mw = float(parameters.get('irradiance_mw_cm2', 100.0))
        nom_pce = float(sprops.get('pce_pct', 23.5))
        nom_voc = float(sprops.get('voc_v', 1.15))
        nom_jsc = float(sprops.get('jsc_ma_cm2', 25.1))
        nom_ff = float(sprops.get('fill_factor_pct', 81.4))
        has_bound_sig = any(k in sprops for k in ('pce_pct', 'voc_v', 'jsc_ma_cm2', 'fill_factor_pct'))
        cal_pen = 3.2 if (not calibrated or calibration_expired) else 0.0
        sun_scale = max(0.1, min(1.5, irrad_mw / 100.0))
        pce_eff = max(0.5, nom_pce * integ * homog - cal_pen - (4.0 if contam else 0.0) + rng.gauss(0.0, 0.14 * noise_scale))
        jsc_eff = max(0.2, nom_jsc * sun_scale * integ + rng.gauss(0.0, 0.08 * noise_scale))
        voc_eff = max(0.05, nom_voc * integ - (0.08 if contam else 0.0) + rng.gauss(0.0, 0.004 * noise_scale))
        reading.update({
            'pce_pct': round(pce_eff, 2),
            'voc_v': round(voc_eff, 4),
            'jsc_ma_cm2': round(jsc_eff, 3),
            'fill_factor_pct': round(max(10.0, min(92.0, nom_ff * integ + rng.gauss(0.0, 0.35 * noise_scale))), 2),
            'irradiance_mw_cm2': round(irrad_mw, 2),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'ph_meter':
        # Benchtop glass-electrode pH / mV meter with ATC (Mettler Toledo SevenCompact S220)
        nom_ph = float(sprops.get('ph_value', sprops.get('ph', 7.00)))
        has_bound_sig = any(k in sprops for k in ('ph_value', 'ph'))
        cal_off = (0.45 if (not calibrated or calibration_expired) else 0.0) + (0.65 if contam else 0.0)
        ph_eff = max(0.0, min(14.0, nom_ph + cal_off + rng.gauss(0.0, 0.015 * noise_scale)))
        mv_eff = -(ph_eff - 7.0) * 59.16 * (1.0 + (temp_c - 25.0) / 298.15)
        reading.update({
            'ph_value': round(ph_eff, 3),
            'ph': round(ph_eff, 3),
            'potential_mv': round(mv_eff, 2),
            'electrode_slope_pct': round(99.6 - (6.0 if not calibrated else 0.0), 1),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'uv_curing_lamp':
        # Benchtop 365 nm UV-LED photo-polymerization & encapsulation curing chamber (DELO DELOLUX 20)
        irrad_mw = float(parameters.get('irradiance_mw_cm2', sprops.get('uv_irradiance_mw_cm2', 1200.0)))
        exp_s = float(parameters.get('exposure_s', sprops.get('exposure_s', 15.0)))
        dose_j = (irrad_mw * exp_s) / 1000.0
        nom_conv = float(sprops.get('crosslink_conversion_pct', sprops.get('cure_pct', 96.5)))
        has_bound_sig = any(k in sprops for k in ('crosslink_conversion_pct', 'cure_pct', 'uv_dose_j_cm2'))
        conv_eff = max(5.0, min(99.8, nom_conv * integ - (12.0 if contam else 0.0) + rng.gauss(0.0, 0.4 * noise_scale)))
        reading.update({
            'uv_irradiance_mw_cm2': round(irrad_mw, 1),
            'uv_dose_j_cm2': round(dose_j, 2),
            'crosslink_conversion_pct': round(conv_eff, 2),
            'cure_pct': round(conv_eff, 2),
            'wavelength_nm': 365.0,
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'laser_scriber':
        # Class-1 1064 nm Fiber Laser P1/P2/P3 patterning workstation (Trotec / LPMS-1064)
        nom_gff = float(sprops.get('geometric_fill_factor_pct', sprops.get('gff_pct', 94.2)))
        nom_kerf = float(sprops.get('scribe_width_um', 45.0))
        has_bound_sig = any(k in sprops for k in ('geometric_fill_factor_pct', 'gff_pct', 'scribe_width_um', 'dead_zone_um'))
        cal_pen = 4.5 if (not calibrated or calibration_expired) else 0.0
        gff_eff = max(60.0, min(99.5, nom_gff * integ - cal_pen - (5.0 if contam else 0.0) + rng.gauss(0.0, 0.25 * noise_scale)))
        reading.update({
            'geometric_fill_factor_pct': round(gff_eff, 2),
            'gff_pct': round(gff_eff, 2),
            'scribe_width_um': round(max(10.0, nom_kerf + (12.0 if not calibrated else 0.0) + rng.gauss(0.0, 0.8 * noise_scale)), 1),
            'laser_power_w': float(parameters.get('laser_power_w', 12.0)),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    elif device_type == 'tensile_tester':
        nom_load = float(sprops['peak_load_n']) if 'peak_load_n' in sprops else 42.5
        nom_mod = float(sprops['effective_modulus_mpa']) if 'effective_modulus_mpa' in sprops else 18.4
        has_bound_sig = ('peak_load_n' in sprops or 'effective_modulus_mpa' in sprops)
        peak_n = max(1.0, nom_load * integ + rng.gauss(0.0, 0.35 * noise_scale))
        reading.update({
            'peak_load_n': round(peak_n, 3),
            'effective_modulus_mpa': round(max(0.5, nom_mod * integ + rng.gauss(0.0, 0.25 * noise_scale)), 3),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })
    else:
        nom_sig = float(sprops['signal_value']) if 'signal_value' in sprops else 1.0
        has_bound_sig = 'signal_value' in sprops
        sig_scale = max(0.02, abs(nom_sig))
        rel_noise = rng.gauss(0.0, 0.012 * sig_scale * noise_scale)
        rel_drift = drift * sig_scale
        reading.update({
            'signal_value': round(max(0.0, nom_sig * conc * homog * integ + rel_drift + rel_noise), 5),
            'thermal_equilibrium_delta_c': round(thermal_err_c, 2),
            'model_grounding': 'paper_bound_specimen_signature' if has_bound_sig else 'generic_class_fallback',
        })

    return reading
