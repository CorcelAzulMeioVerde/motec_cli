# M1 Tune — harness analysis (CLI-Anything Phase 1/2)

## Backend

MoTeC M1 Tune 1.5 ships an official COM automation API ("Tune API"). The only
public reference is the sample installed with Tune:

```
C:\Program Files\MoTeC\M1\Tune\1.5\Samples\TuneAPI\C#\SampleAPI.cs
C:\Program Files\MoTeC\M1\Tune\1.5\Samples\TuneAPI\C#\OleMessageFilter.cs
```

* Type library: `M1Tune`, GUID `{A4C70054-9469-4E93-99AC-F5D16CBDC31E}`
* Coclass `Tune`; main interface `IMtcM1TuneApplication1`
* Secondary interfaces used via cast: `IMtcPackages2`, `IMtcPackage3`
* Licence gate: `IsActivated()` must be true (separate "Tune API licence"). Verified 2026-12-03: without it COM connects but the API reports 0 installed packages and 0 devices.
* Out-of-process server with GUI: calls can be rejected while Tune shows a
  modal dialog (`RPC_E_CALL_REJECTED`), hence the retry in `retry_busy`.

We bind with `comtypes` (type-library binding like the C# interop) and use
**only members that appear in SampleAPI.cs**:

| Area | Members |
|------|---------|
| app | `Visible`, `IsActivated()`, `Exit()` |
| workspaces | `RecentWorkspaces[i].Path`, `WorkspaceLoad(path)` |
| packages | `InstalledPackages` (`FileName, VehicleId, SerialNumber, Comment, FirmwareVersionName, FirmwareVersion, Hardware, ModifiedDateTime, ImportedDateTime`), `RecentPackages[i].Path`, `Packages.Load(path, false)`, `IMtcPackages2.AddCompare/CloseComparePackages`, `IMtcPackage3.Name/IsMain/Connected/Save()/SaveAs(name, comment)/Send(serial)` |
| devices | `Devices.Count`, `Devices[i].Serial`, `Devices.Connect(serial)`, `Devices.RetrieveLogData(serial)` |
| login | `AutoLoginManager.Enabled/SetLoginPassword/SetLoginKey/SetAutoLoginName` |
| DAQ | `DAQ.GetRealTimeValueAll()`, `DAQ.GetRealTimeValue(string[])`, `DAQ.GetValue(string[], µs)`, `DAQ.Time`; values have `DisplayName/DisplayValue/DisplayUnit` |
| parameters | `Parameters[name].Site.Device.Value`, `.Enumeration` (`EnumeratorByDisplayName[name].Value`, items `Value/DisplayName`) |
| tables | `Tables[name]`, `XAxis/YAxis/ZAxis` (`Enabled, UsedSites, MaxSites, Site[i].Display.DisplayValue, Shape{Enabled, Values, Unit}`), `Site[x,y,z].Display/Device.Value`, `ReShape(x, y, z, true)` |

## Data model / files

* `~/Documents/MoTeC/M1/Packages/*.m1pkg` — packages (proprietary chunk format,
  see `core/pkgfile.py` for the reverse-engineered layout)
* `~/Documents/MoTeC/M1/Tune/1.5/Workspaces/<name>/` — workspace XML files
* A package embeds (xz): an **A2L** file, the **TuneConfig XML** with the full
  definition of every channel/parameter/table (names, types, device units,
  min/max, axes, enums, help), and `cal_flags.bin`.
* Calibration values (`.ecu_cal` / `data.bin`) are encrypted per security
  group and signed. We do not decrypt or write packages; values are accessed
  only through the COM API.

## Known limits / open questions

1. Requires the Tune API licence. Verified 2026-12-03: the target PC has none.
2. Windows only; Tune runs with its GUI (no headless mode).
3. `RetrieveLogData` opens a dialog that needs a person.
4. The sample writes parameters via `Site.Device.Value` and table cells via
   `Site.Display.Value`; the semantic difference (device vs display units) is
   inferred, not documented. Both layers are exposed (`--layer`).
5. Whether parameter writes work offline (no ECU connected) is not documented;
   the sample always connects first.
6. Display-name lookup for parameters/tables is what the sample uses; whether
   dotted names are also accepted by `Parameters[...]` is untested.

## Route without the API licence: Export/Import Configuration (GUI)

The target PC has no Tune API licence (`IsActivated()` is false; the API then
shows 0 packages). The licence-free route uses M1 Tune's own menus, which any
user can click:

* **File > Export Configuration...** → dialog "Export Configuration"
  (radio *Export All Items* / *Export Selected Items*, checkboxes *Show invalid
  items* / *Show difference items*, button *Export...* id 1) → Windows save
  dialog "Export M1 Configuration" (type *M1 Configuration (\*.m1cfg)*, file
  name box id 1148, *Save* id 1) → message box "Export Succeeded".
* **File > Import Configuration...** → Windows open dialog → **imports as
  soon as Open is pressed, no confirmation** → "Import Results" (warnings
  list, Close). Observed 2026-12-03 on Tune 1.5.0.439, unintentionally: the
  first `config import` "inspect" mode assumed a confirmation step and
  imported a full export into the open package (not saved by us, but Package
  Auto Save is on).
* **Importing a full export is not neutral.** Re-importing the package's own
  export, unchanged, gave 59 warnings ("'X' axis is readonly and cannot be
  imported", "'... Resource' is readonly") and a re-export then differed in
  56 items plus 62 new ones: every sensor `...Calibration.Proxy` went from its
  sensor (Bosch/CAN ...) to "Manual" (which exposes the manual calibration
  items), and tables such as Engine.Efficiency.Value, Fuel.Mixture Aim.Main,
  Fuel.Cylinder N Trim and Knock.* changed. Probable cause (not confirmed):
  items are applied in file order, and setting a proxy/resource resets the
  items that depend on it. Hence `config import` refuses files with more than
  `--max-items` (20) items, and `--verify-base` re-exports after the import
  and reports anything Tune changed beyond the file.
* Menus: the menu bar is a custom `MtcCommandBar`; a mouse click on *File*
  opens a standard `#32768` popup. Its HMENU (MN_GETHMENU) gives the item
  list (and the enabled state); the click point is the UIA MenuItem rectangle,
  and the element under that point is checked before clicking.
  `GetMenuItemRect` is not used: on the PC's 125 % display it returned 96-DPI
  coordinates and the click landed on another item ("Add Compare Package"). Keyboard access keys are
  ambiguous (*Open &ECU* and *&Export Configuration* share E) and keys typed
  into a focused grid can change values (Z, I, H, =, Backspace, Del, PgUp/PgDn,
  Space, F2), so the driver uses clicks only, with Alt+F only as a fallback to
  open the menu.
* Values inside Tune's grids are owner-drawn and not exposed to UI Automation;
  the `.m1cfg` is the only complete, structured read path without the API.
* Tune options seen on the PC: **Package Auto Save every 60 s** (an import is
  saved into the package within a minute), default login *Category 2026*.
  *File > Export Data* is disabled; *Print to Clipboard* gives only an image.

### .m1cfg format (observed, M1 Tune 1.5)

See `core/m1cfg.py`. XML, LF, one-space indent, every value in CDATA on its own
line. `<Parameter Name=dotted><Cell Type [Unit]>`; `<Table Name>` with
`<X>/<Y>/<Z>/<Body>` each holding `<Cells Type Unit>` of `<Cell Site="x,y,z"
[State]>`. Types: `enum` (option text), `f32` (`%.17e` of the float32 value),
`s32`, `u32` (hex, width kept), `s32e7` (integer = degrees × 1e7, inferred
from GPS coordinates). `State="4"` appears on some cells; its meaning is
unknown and it is preserved. Units are internal (deg/s, Pa, m/s, ratio, C, V,
s, LA). A real export of 2.8 MB (1217 parameters, 162 tables, 31842 table
cells) re-serialises byte for byte, and every number re-encodes to the same
text. Enum texts and units match the package TuneConfig catalog (397/397 enum
values valid; 1167/1217 parameter names found, the 50 missing are
`...Calibration.Proxy` items).

### Open questions for the GUI route

1. Whether a small partial import (one table, one parameter) changes only
   that item. Needs a test on a throwaway copy of a package, with
   `--verify-base`.
2. Which items cascade (proxies, resources) and in what order Tune applies them.
3. Whether Import respects security groups / locked items the same way the GUI does.
