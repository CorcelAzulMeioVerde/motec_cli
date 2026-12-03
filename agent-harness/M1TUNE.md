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

1. Requires the Tune API licence. Not verified on the target PC yet.
2. Windows only; Tune runs with its GUI (no headless mode).
3. `RetrieveLogData` opens a dialog that needs a person.
4. The sample writes parameters via `Site.Device.Value` and table cells via
   `Site.Display.Value`; the semantic difference (device vs display units) is
   inferred, not documented. Both layers are exposed (`--layer`).
5. Whether parameter writes work offline (no ECU connected) is not documented;
   the sample always connects first.
6. Display-name lookup for parameters/tables is what the sample uses; whether
   dotted names are also accepted by `Parameters[...]` is untested.
