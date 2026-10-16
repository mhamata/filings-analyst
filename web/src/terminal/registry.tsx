// The window registry: the single place that imports the window components,
// one per function code. Later slices replace files in windows/ only.
import type { ComponentType } from "react";

import type { FnCode } from "./catalog";
import { ALRTWindow } from "./windows/ALRT";
import { CALWindow } from "./windows/CAL";
import { CFWindow } from "./windows/CF";
import { DESWindow } from "./windows/DES";
import { ECOWindow } from "./windows/ECO";
import { ECSTWindow } from "./windows/ECST";
import { EEWindow } from "./windows/EE";
import { ERNWindow } from "./windows/ERN";
import { EVTWindow } from "./windows/EVT";
import { FAWindow } from "./windows/FA";
import { COTWindow } from "./windows/COT";
import { FXCWindow } from "./windows/FXC";
import { GWindow } from "./windows/G";
import { GCWindow } from "./windows/GC";
import { GUIDWindow } from "./windows/GUID";
import { KPIWindow } from "./windows/KPI";
import { NWindow } from "./windows/N";
import { NOTEWindow } from "./windows/NOTE";
import { NRGWindow } from "./windows/NRG";
import { OWNWindow } from "./windows/OWN";
import { PROFWindow } from "./windows/PROF";
import { QMWindow } from "./windows/QM";
import { TEAMWindow } from "./windows/TEAM";
import { TRWindow } from "./windows/TR";
import { VALWindow } from "./windows/VAL";
import { WindowPlaceholder } from "./windows/WindowPlaceholder";

export const WINDOW_COMPONENTS: Readonly<Record<FnCode, ComponentType>> = {
  DES: DESWindow, PROF: PROFWindow, VAL: VALWindow, KPI: KPIWindow, OWN: OWNWindow, G: GWindow,
  FA: FAWindow, ERN: ERNWindow, EE: EEWindow, GUID: GUIDWindow, EVT: EVTWindow, TR: TRWindow,
  CF: CFWindow, N: NWindow, QM: QMWindow, CAL: CALWindow, ECO: ECOWindow, NOTE: NOTEWindow, ALRT: ALRTWindow, TEAM: TEAMWindow,
  GC: GCWindow, ECST: ECSTWindow, FXC: FXCWindow, NRG: NRGWindow, COT: COTWindow,
  // Planned market windows (M3) show the standard placeholder until their session lands.
  WMAC: WindowPlaceholder,
};
