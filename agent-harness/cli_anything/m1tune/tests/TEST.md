# TEST.md — cli-anything-m1tune

## Part 1 — Test plan

| File | Scope | Count |
|------|-------|-------|
| `test_core.py` | ops / journal / CSV / CLI against `tests/fakes.py`, an in-memory copy of the COM object model used by MoTeC's SampleAPI.cs | 43 |
| `test_pkgfile.py` | offline `.m1pkg` parser and TuneConfig catalog on synthetic packages built byte-by-byte; one optional real-package test (`M1TUNE_TEST_PKG`) | 16 |
| `test_full_e2e.py` | the installed `cli-anything-m1tune` command against the **real** M1 Tune (opt-in `M1TUNE_E2E=1`, writes only with `M1TUNE_E2E_WRITE=1`) | 5 |

Unit coverage:
* packages: list/filter, load by path / exact comment (+hardware) / recent index, compare add/close, save, send, missing-package errors
* ECU: connect + wait, no device, retrieve-log manual-step note
* login: password/key/guest sequences identical to the sample; password only from env
* channels: all, get with missing names, value at telemetry time and its bound
* parameters: numeric, enum by display name, invalid enum, dry-run, layers, read-back
* tables: shape and `values[z][y][x]`, cell bounds, batch set, reshape (interpolate=true, untouched axes kept), dry-run
* CSV: 1-D/2-D/3-D round trip, shape mismatch, non-numeric, import writes only changed cells
* journal + undo: param and table undo, undone entries skipped, nothing-to-undo
* CLI: JSON output/errors, `--yes` gates, `M1TUNE_READONLY`, negative numbers as values, non-Windows error, licence check, busy-retry (RPC_E_CALL_REJECTED)
* offline: metadata/scalars/SYSTEMTIME, nested dicts, xz discovery inside opaque blobs, corrupt xz skipped, bad magic/overrun/truncation, catalog names/units/limits/axes/enums/help, `--check-limits` blocks before any COM call

E2E workflows (real Tune):
1. `doctor` → type library registered, COM connected, API licence active
2. `package list` → installed packages with FileName/Comment/Hardware
3. `package load` → `package loaded` → `table get/export "Ignition Timing Main"` (CSV shape checked)
4. `param get` + `param set --dry-run` round trip
5. (write) `param set` +1 → read-back → `history undo` → original value

Deviation from the CLI-Anything rule "E2E fails, never skips": the E2E file is
skipped unless `M1TUNE_E2E=1`, because it needs Windows + a licensed M1 Tune
(and may talk to an ECU). With `M1TUNE_E2E=1` missing software makes it fail.

## Part 2 — Results

Run on Linux (cloud), Python 3.13, with `M1TUNE_TEST_PKG` pointing at a real
M1 Tune 1.5 package (Brazil Stock Car LT1, M142, 01.01.0115). The 5 E2E tests
were skipped because this machine has no M1 Tune.

```
cli_anything/m1tune/tests/test_core.py::test_installed_packages_and_filters PASSED [  1%]
cli_anything/m1tune/tests/test_core.py::test_load_by_comment_exact_like_sample PASSED [  3%]
cli_anything/m1tune/tests/test_core.py::test_load_requires_one_selector PASSED [  4%]
cli_anything/m1tune/tests/test_core.py::test_load_recent_and_out_of_range PASSED [  6%]
cli_anything/m1tune/tests/test_core.py::test_compare_add_and_close PASSED [  7%]
cli_anything/m1tune/tests/test_core.py::test_save_send_journaled PASSED [  9%]
cli_anything/m1tune/tests/test_core.py::test_no_main_package_errors PASSED [ 10%]
cli_anything/m1tune/tests/test_core.py::test_ecu_connect_and_status PASSED [ 12%]
cli_anything/m1tune/tests/test_core.py::test_ecu_none_found PASSED [ 14%]
cli_anything/m1tune/tests/test_core.py::test_retrieve_log_notes_manual_step PASSED [ 15%]
cli_anything/m1tune/tests/test_core.py::test_login_password_sequence_matches_sample PASSED [ 17%]
cli_anything/m1tune/tests/test_core.py::test_login_guest_uses_empty_name PASSED [ 18%]
cli_anything/m1tune/tests/test_core.py::test_channels PASSED [ 20%]
cli_anything/m1tune/tests/test_core.py::test_channel_at_time_bounds PASSED [ 21%]
cli_anything/m1tune/tests/test_core.py::test_channel_id PASSED [ 23%]
cli_anything/m1tune/tests/test_core.py::test_param_get_enum_name PASSED [ 25%]
cli_anything/m1tune/tests/test_core.py::test_param_set_numeric_and_journal PASSED [ 26%]
cli_anything/m1tune/tests/test_core.py::test_param_set_enum PASSED [ 28%]
cli_anything/m1tune/tests/test_core.py::test_param_set_dry_run_does_not_write PASSED [ 29%]
cli_anything/m1tune/tests/test_core.py::test_param_errors PASSED [ 31%]
cli_anything/m1tune/tests/test_core.py::test_table_get_shape_and_values PASSED [ 32%]
cli_anything/m1tune/tests/test_core.py::test_table_set_cells_bounds_and_undo PASSED [ 34%]
cli_anything/m1tune/tests/test_core.py::test_undo_param_then_nothing_left PASSED [ 35%]
cli_anything/m1tune/tests/test_core.py::test_reshape_calls_tune_with_interpolate PASSED [ 37%]
cli_anything/m1tune/tests/test_core.py::test_reshape_dry_run PASSED [ 39%]
cli_anything/m1tune/tests/test_core.py::test_csv_roundtrip_2d PASSED [ 40%]
cli_anything/m1tune/tests/test_core.py::test_csv_1d_and_shape_mismatch PASSED [ 42%]
cli_anything/m1tune/tests/test_core.py::test_csv_3d_blocks PASSED [ 43%]
cli_anything/m1tune/tests/test_core.py::test_csv_non_numeric PASSED [ 45%]
cli_anything/m1tune/tests/test_core.py::test_journal_undo_skips_undone PASSED [ 46%]
cli_anything/m1tune/tests/test_core.py::test_cli_param_set_and_get_json PASSED [ 48%]
cli_anything/m1tune/tests/test_core.py::test_cli_send_requires_yes PASSED [ 50%]
cli_anything/m1tune/tests/test_core.py::test_cli_readonly_env_blocks_writes PASSED [ 51%]
cli_anything/m1tune/tests/test_core.py::test_cli_table_set_cell_syntax PASSED [ 53%]
cli_anything/m1tune/tests/test_core.py::test_cli_table_export_import PASSED [ 54%]
cli_anything/m1tune/tests/test_core.py::test_cli_reshape_rejects_descending PASSED [ 56%]
cli_anything/m1tune/tests/test_core.py::test_cli_login_password_from_env PASSED [ 57%]
cli_anything/m1tune/tests/test_core.py::test_cli_history_list_and_undo PASSED [ 59%]
cli_anything/m1tune/tests/test_core.py::test_cli_offline_on_non_windows_error_is_clear PASSED [ 60%]
cli_anything/m1tune/tests/test_core.py::test_licence_required PASSED [ 62%]
cli_anything/m1tune/tests/test_core.py::test_retry_busy_retries_then_succeeds PASSED [ 64%]
cli_anything/m1tune/tests/test_core.py::test_retry_busy_does_not_swallow_other_errors PASSED [ 65%]
cli_anything/m1tune/tests/test_core.py::test_cli_negative_values_are_not_options PASSED [ 67%]
cli_anything/m1tune/tests/test_full_e2e.py::test_doctor_live_ready SKIPPED [ 68%]
cli_anything/m1tune/tests/test_full_e2e.py::test_installed_packages_listed SKIPPED [ 70%]
cli_anything/m1tune/tests/test_full_e2e.py::test_load_package_and_read_objects SKIPPED [ 71%]
cli_anything/m1tune/tests/test_full_e2e.py::test_param_dry_run_reports_current_value SKIPPED [ 73%]
cli_anything/m1tune/tests/test_full_e2e.py::test_param_write_then_undo SKIPPED [ 75%]
cli_anything/m1tune/tests/test_pkgfile.py::test_parse_metadata PASSED [ 76%]
cli_anything/m1tune/tests/test_pkgfile.py::test_summary_and_embedded PASSED [ 78%]
cli_anything/m1tune/tests/test_pkgfile.py::test_a2l_and_tuneconfig PASSED [ 79%]
cli_anything/m1tune/tests/test_pkgfile.py::test_extract PASSED [ 81%]
cli_anything/m1tune/tests/test_pkgfile.py::test_tree_has_keys PASSED [ 82%]
cli_anything/m1tune/tests/test_pkgfile.py::test_bad_magic PASSED [ 84%]
cli_anything/m1tune/tests/test_pkgfile.py::test_overrun PASSED [ 85%]
cli_anything/m1tune/tests/test_pkgfile.py::test_truncated_header PASSED [ 87%]
cli_anything/m1tune/tests/test_pkgfile.py::test_corrupt_xz_is_skipped PASSED [ 89%]
cli_anything/m1tune/tests/test_pkgfile.py::test_catalog_objects PASSED [ 90%]
cli_anything/m1tune/tests/test_pkgfile.py::test_catalog_enum_and_disabled_max PASSED [ 92%]
cli_anything/m1tune/tests/test_pkgfile.py::test_catalog_search_and_counts PASSED [ 93%]
cli_anything/m1tune/tests/test_pkgfile.py::test_check_value PASSED [ 95%]
cli_anything/m1tune/tests/test_pkgfile.py::test_cli_inspect PASSED [ 96%]
cli_anything/m1tune/tests/test_pkgfile.py::test_cli_check_limits_blocks_before_com PASSED [ 98%]
cli_anything/m1tune/tests/test_pkgfile.py::test_real_package PASSED [100%]
======================== 59 passed, 5 skipped in 0.79s =========================
```

Real package check: 3432 parameters, 3045 channels, 448 tables in the catalog;
A2L and TuneConfig found.

**Not yet verified:** anything that talks to the real COM API. Run
`test_full_e2e.py` on the M1 Tune PC and append the output here.

### Real M1 Tune run — 2026-12-03, DESKTOP-FIFTUDQ (Windows, Python 3.13.17, comtypes 1.5.0)

Read-only (`M1TUNE_READONLY=1`, no `--yes`, no `M1TUNE_E2E_WRITE`).

* `doctor`: type library registered (versions 1.4, 1.5, 1.6), **COM connected**,
  `api_licence: false`, `installed_packages: 0`, `devices: 0` → `live_ready: false`
  (exit 2). The 0 counts while 36 packages exist on disk suggest Tune hides
  data from the API without the licence.
* `app status`, `package list`, `package recent`, `ecu list`: exit 1 with the
  licence BackendError (no COM exception).
* `test_full_e2e.py` with `M1TUNE_E2E=1`: 4 failed (all on the licence check),
  1 skipped (write test). Expected until the Tune API licence is activated.
* `inspect scan` on `Documents\MoTeC\M1\Packages`: **36/36 packages parsed, 0 errors**
  (Brazil Stock Car LT1, M142; firmware 01.01.0114 / 01.01.0115 / 01.11.0170).
* Interfaces in the type library: IMtcAdjustItem, IMtcApplication,
  IMtcAutoLoginManager, IMtcChannel(s), IMtcDAQ, IMtcDAQValue, IMtcDataArray(2),
  IMtcDataLayer(s), IMtcDevice(s), IMtcEnumeration(s), IMtcEnumerator,
  IMtcInstalledPackages, IMtcM1BuildApplication, IMtcM1TuneApplication(0/1),
  IMtcMarker*, IMtcMinMaxValidator, IMtcPackage(1/2/3), IMtcPackageInfo(1),
  IMtcPackages(1/2), IMtcParameter(s), IMtcQueryAPI, IMtcRange*, IMtcRecentFile(s),
  IMtcSite, IMtcSiteValue, IMtcTable, IMtcTableAxis, IMtcTableAxisShape,
  IMtcTables; coclasses Tune, Tune0, Tune1, Tune2.

## Config route (.m1cfg, no licence) — 2026-12-03

New: `core/m1cfg.py`, `utils/gui_backend.py`, CLI group `config`,
`tests/test_m1cfg.py` (unit + CLI, synthetic export), `tests/test_gui_e2e.py`
(opt-in `M1TUNE_GUI_E2E=1`, real Tune window: export + import inspect, never imports).

```
M1TUNE_TEST_CFG=<real export> pytest -q cli_anything/m1tune/tests
89 passed, 8 skipped in 0.43s        (skips: COM E2E x5, GUI E2E x2, real .m1pkg x1)
```

Real export from the PC (2,802,831 bytes, 1217 parameters, 162 tables, 31842
cells): parse 0.13 s, **byte-identical** re-serialisation, all f32/s32/u32/s32e7
values re-encode to the same text, CSV export → import of
`Ignition.Timing.Main` (31×21×2) gives a byte-identical file. Checked against
the package catalog: 397/397 enum values are valid options; units match.

### Real Tune window — 2026-12-03, DESKTOP-FIFTUDQ, M1 Tune 1.5.0.439, 125 % display

* install of 0.2.0 (pywinauto) OK; offline suite 85 passed, 10 skipped.
* `config gui-status`: pid, title "M142 #34565 SN83 - MoTeC M1 Tune ...", no dialogs.
* `config export` (bb954e0) **failed**: the click hit "Add Compare Package"
  (opened "Select Compare Packages", cancelled). Cause: GetMenuItemRect gives
  96-DPI coordinates on a 125 % display. With the click taken from the UIA
  rectangle: export OK, 2,802,831 bytes, 1217/162/31842, identical (diff empty)
  to the earlier manual export.
* `config import` without `--yes` (bb954e0 logic) **imported**: Tune has no
  confirmation step. Result dialog "Import Results", 59 warnings (readonly axes
  and resources). Re-export differed: 56 changed + 62 new items (sensor proxies
  → Manual, Engine.Efficiency.Value, Fuel.Mixture Aim.Main, cylinder trims,
  Knock.*). The package was left modified and unsaved for the user to discard.

Fixed after this run: UIA-based menu click with an element-under-point check;
`import` without `--yes` cancels the file dialog; `--max-items` guard;
`--verify-base`. The fixed GUI code has **not** been re-run on the PC yet.
